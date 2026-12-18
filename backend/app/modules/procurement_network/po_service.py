"""Purchase Order creation, idempotency, controlled state transitions, and isolation (Checkpoint 6.9)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Tuple
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import (
    PurchaseOrderStatus,
    QuotationStatus,
    RFQStatus,
    UserRole,
    VerificationStatus,
)
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.normalization.models import Part
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.notifications.service import create_notification
from app.modules.procurement_network.events import record_procurement_event
from app.modules.procurement_network.models import (
    ProcurementEvent,
    PurchaseOrder,
    PurchaseOrderItem,
    Quotation,
    RFQ,
)
from app.modules.procurement_network.quotation_service import _is_quotation_expired
from app.modules.procurement_network.rfq_service import SUPPLIER_ELIGIBLE_ORG_TYPES
from app.modules.procurement_network.schemas import (
    ProcurementEventResponse,
    PurchaseOrderCreateRequest,
    PurchaseOrderListResponse,
    PurchaseOrderResponse,
    PurchaseOrderTransitionRequest,
)

# Map (current_status, target_status) -> allowed party ("BUYER", "SUPPLIER", or "BOTH")
_PO_TRANSITIONS: Dict[Tuple[PurchaseOrderStatus, PurchaseOrderStatus], str] = {
    (PurchaseOrderStatus.DRAFT, PurchaseOrderStatus.SUBMITTED): "BUYER",
    (PurchaseOrderStatus.DRAFT, PurchaseOrderStatus.CANCELLED): "BUYER",
    (PurchaseOrderStatus.SUBMITTED, PurchaseOrderStatus.ACKNOWLEDGED): "SUPPLIER",
    (PurchaseOrderStatus.SUBMITTED, PurchaseOrderStatus.REJECTED): "SUPPLIER",
    (PurchaseOrderStatus.SUBMITTED, PurchaseOrderStatus.CANCELLED): "BUYER",
    (PurchaseOrderStatus.ACKNOWLEDGED, PurchaseOrderStatus.PROCESSING): "SUPPLIER",
    (PurchaseOrderStatus.ACKNOWLEDGED, PurchaseOrderStatus.CANCELLED): "BUYER",
    (PurchaseOrderStatus.PROCESSING, PurchaseOrderStatus.SHIPPED): "SUPPLIER",
    (PurchaseOrderStatus.SHIPPED, PurchaseOrderStatus.DELIVERED): "BOTH",
    (PurchaseOrderStatus.DELIVERED, PurchaseOrderStatus.COMPLETED): "BUYER",
}


def _generate_order_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"PO-{stamp}-{uuid4().hex[:6].upper()}"


def _build_po_response(db: Session, po: PurchaseOrder) -> PurchaseOrderResponse:
    buyer_org = po.buyer_organization or db.get(Organization, po.buyer_organization_id)
    sup_org = po.supplier_organization or db.get(Organization, po.supplier_organization_id)
    events = [
        ProcurementEventResponse.model_validate(e)
        for e in db.execute(
            select(ProcurementEvent)
            .where(ProcurementEvent.entity_type == "PURCHASE_ORDER", ProcurementEvent.entity_id == po.id)
            .order_by(ProcurementEvent.created_at.asc())
        )
        .scalars()
        .all()
    ]
    return PurchaseOrderResponse(
        id=po.id,
        order_number=po.order_number,
        buyer_organization_id=po.buyer_organization_id,
        buyer_organization_name=buyer_org.name if buyer_org else "Buyer Organization",
        supplier_organization_id=po.supplier_organization_id,
        supplier_organization_name=sup_org.name if sup_org else "Verified Supplier",
        created_by_user_id=po.created_by_user_id,
        rfq_id=po.rfq_id,
        quotation_id=po.quotation_id,
        part_id=po.part_id,
        part_number_snapshot=po.part_number_snapshot,
        part_name_snapshot=po.part_name_snapshot,
        quantity=po.quantity,
        unit=po.unit,
        unit_price=po.unit_price,
        total_amount=po.total_amount,
        currency=po.currency,
        condition=po.condition,
        delivery_city=po.delivery_city,
        delivery_state=po.delivery_state,
        delivery_country=po.delivery_country,
        delivery_address=po.delivery_address,
        notes=po.notes,
        carrier_name=po.carrier_name,
        shipping_reference=po.shipping_reference,
        expected_delivery_date=po.expected_delivery_date,
        status=po.status,
        submitted_at=po.submitted_at,
        acknowledged_at=po.acknowledged_at,
        shipped_at=po.shipped_at,
        delivered_at=po.delivered_at,
        completed_at=po.completed_at,
        cancelled_at=po.cancelled_at,
        rejected_at=po.rejected_at,
        cancellation_reason=po.cancellation_reason,
        created_at=po.created_at,
        updated_at=po.updated_at,
        events=events,
    )


def _load_po_with_access(db: Session, po_id: UUID, caller: CallerContext) -> PurchaseOrder:
    po = db.execute(
        select(PurchaseOrder)
        .options(
            selectinload(PurchaseOrder.buyer_organization),
            selectinload(PurchaseOrder.supplier_organization),
        )
        .where(PurchaseOrder.id == po_id)
    ).scalar_one_or_none()
    if po is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "PO_NOT_FOUND", "Purchase order not found.")

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_party = caller.organization_id in {po.buyer_organization_id, po.supplier_organization_id}
    if not (is_admin or is_party):
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "PO_ACCESS_DENIED",
            "You do not have permission to access this purchase order.",
        )
    return po


def create_purchase_order(
    db: Session,
    payload: PurchaseOrderCreateRequest,
    caller: CallerContext,
) -> PurchaseOrderResponse:
    """Create a Purchase Order from a valid/accepted quotation or direct verified supplier offer."""
    now = datetime.now(timezone.utc)

    # Scoped idempotency
    if payload.idempotency_key:
        existing = db.execute(
            select(PurchaseOrder)
            .options(
                selectinload(PurchaseOrder.buyer_organization),
                selectinload(PurchaseOrder.supplier_organization),
            )
            .where(
                PurchaseOrder.buyer_organization_id == caller.organization_id,
                PurchaseOrder.idempotency_key == payload.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return _build_po_response(db, existing)

    buyer_org = db.get(Organization, caller.organization_id)
    if buyer_org is None or buyer_org.verification_status != VerificationStatus.VERIFIED:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "VERIFIED_ORGANIZATION_REQUIRED",
            "Your organization must be verified before creating purchase orders.",
        )

    rfq_id: Optional[UUID] = None
    quotation_id: Optional[UUID] = None
    source_inventory_id: Optional[UUID] = None

    if payload.quotation_id is not None:
        quote = db.execute(
            select(Quotation)
            .options(selectinload(Quotation.rfq))
            .where(Quotation.id == payload.quotation_id)
        ).scalar_one_or_none()
        if quote is None:
            raise AppException(status.HTTP_404_NOT_FOUND, "QUOTATION_NOT_FOUND", "Referenced quotation not found.")
        rfq = quote.rfq
        if rfq is None or (rfq.buyer_organization_id != caller.organization_id and caller.role != UserRole.NETWORK_ADMIN):
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "BUYER_REQUIRED",
                "Only the buyer organization that issued the RFQ can create a purchase order from this quotation.",
            )
        if quote.status in {QuotationStatus.REJECTED, QuotationStatus.WITHDRAWN, QuotationStatus.EXPIRED}:
            raise AppException(
                status.HTTP_409_CONFLICT,
                "QUOTATION_NOT_VALID_FOR_PO",
                f"Cannot create a Purchase Order from quotation in status '{quote.status.value}'.",
            )
        if _is_quotation_expired(quote, now):
            quote.status = QuotationStatus.EXPIRED
            db.commit()
            raise AppException(
                status.HTTP_409_CONFLICT,
                "QUOTATION_EXPIRED",
                "Cannot create a Purchase Order from an expired quotation.",
            )
        if quote.compatibility_classification == CompatibilityClassification.INCOMPATIBLE.value:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INCOMPATIBLE_QUOTATION_BLOCKED",
                "Cannot create a Purchase Order from an INCOMPATIBLE quotation.",
            )

        # Prevent duplicate active POs against the same quotation
        active_po = db.execute(
            select(PurchaseOrder).where(
                PurchaseOrder.quotation_id == quote.id,
                PurchaseOrder.status.notin_([PurchaseOrderStatus.CANCELLED, PurchaseOrderStatus.REJECTED]),
            )
        ).scalar_one_or_none()
        if active_po is not None:
            raise AppException(
                status.HTTP_409_CONFLICT,
                "PO_ALREADY_EXISTS_FOR_QUOTATION",
                f"An active Purchase Order ({active_po.order_number}) already exists for this quotation.",
            )

        if quote.status == QuotationStatus.PENDING:
            if rfq.selected_quotation_id is not None and rfq.selected_quotation_id != quote.id:
                raise AppException(
                    status.HTTP_409_CONFLICT,
                    "SELECTION_CONFLICT",
                    "Another quotation has already been selected for this RFQ.",
                )
            quote.status = QuotationStatus.ACCEPTED
            rfq.selected_quotation_id = quote.id
            rfq.status = RFQStatus.CLOSED
            rfq.closed_at = now
            other_quotes = db.execute(
                select(Quotation).where(Quotation.rfq_id == rfq.id, Quotation.id != quote.id)
            ).scalars().all()
            for oq in other_quotes:
                if oq.status == QuotationStatus.PENDING:
                    oq.status = QuotationStatus.REJECTED

        supplier_org_id = quote.supplier_organization_id
        part_id = quote.part_id
        part_obj = db.get(Part, part_id) if part_id else None
        part_number_snap = part_obj.canonical_part_number if part_obj else rfq.requested_part_number
        part_name_snap = part_obj.name if part_obj else rfq.requested_part_name
        qty = payload.quantity if payload.quantity is not None else quote.offered_quantity
        if qty > quote.offered_quantity:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "QUANTITY_EXCEEDS_QUOTATION",
                f"Requested PO quantity ({qty}) exceeds quoted quantity ({quote.offered_quantity}).",
            )
        unit_label = payload.unit or rfq.unit
        unit_price = quote.unit_price
        currency = quote.currency
        condition = quote.condition
        rfq_id = rfq.id
        quotation_id = quote.id
        source_inventory_id = quote.source_inventory_id
    else:
        assert payload.supplier_organization_id is not None
        if payload.supplier_organization_id == caller.organization_id:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "SELF_PO_NOT_ALLOWED",
                "Cannot issue a Purchase Order to your own organization.",
            )
        sup_org = db.get(Organization, payload.supplier_organization_id)
        if (
            sup_org is None
            or sup_org.verification_status != VerificationStatus.VERIFIED
            or sup_org.org_type not in SUPPLIER_ELIGIBLE_ORG_TYPES
        ):
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_SUPPLIER",
                "Target supplier organization must be verified.",
            )
        supplier_org_id = sup_org.id
        part_obj = db.get(Part, payload.part_id) if payload.part_id else None
        if payload.part_id is not None and part_obj is None:
            raise AppException(status.HTTP_404_NOT_FOUND, "PART_NOT_FOUND", "Referenced part was not found.")
        part_id = part_obj.id if part_obj else None
        part_number_snap = (
            payload.part_number_snapshot.strip()
            if payload.part_number_snapshot and payload.part_number_snapshot.strip()
            else (part_obj.canonical_part_number if part_obj else None)
        )
        part_name_snap = (
            payload.part_name_snapshot.strip()
            if payload.part_name_snapshot and payload.part_name_snapshot.strip()
            else (part_obj.name if part_obj else "")
        )
        assert payload.quantity is not None and payload.unit_price is not None
        qty = payload.quantity
        unit_label = payload.unit.strip()
        unit_price = payload.unit_price
        currency = payload.currency.strip().upper()
        condition = payload.condition

    total_amount = (unit_price * Decimal(qty)).quantize(Decimal("0.01"))
    initial_status = PurchaseOrderStatus.SUBMITTED if payload.submit_immediately else PurchaseOrderStatus.DRAFT

    po = PurchaseOrder(
        order_number=_generate_order_number(),
        buyer_organization_id=caller.organization_id,
        supplier_organization_id=supplier_org_id,
        created_by_user_id=caller.user_id,
        rfq_id=rfq_id,
        quotation_id=quotation_id,
        part_id=part_id,
        part_number_snapshot=part_number_snap,
        part_name_snapshot=part_name_snap,
        quantity=qty,
        unit=unit_label,
        unit_price=unit_price,
        total_amount=total_amount,
        currency=currency,
        condition=condition,
        delivery_city=payload.delivery_city or buyer_org.city,
        delivery_state=payload.delivery_state or buyer_org.state,
        delivery_country=payload.delivery_country or buyer_org.country,
        delivery_address=payload.delivery_address or buyer_org.address,
        notes=payload.notes.strip() if payload.notes else None,
        status=initial_status,
        idempotency_key=payload.idempotency_key,
        submitted_at=now if payload.submit_immediately else None,
    )
    db.add(po)
    db.flush()

    db.add(
        PurchaseOrderItem(
            purchase_order_id=po.id,
            line_number=1,
            part_id=part_id,
            source_inventory_id=source_inventory_id,
            part_number_snapshot=part_number_snap,
            part_name_snapshot=part_name_snap,
            ordered_quantity=qty,
            unit=unit_label,
            unit_price=unit_price,
            condition=condition,
        )
    )
    db.flush()

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="PO_SUBMITTED" if payload.submit_immediately else "PO_DRAFT_CREATED",
        previous_status=None,
        new_status=initial_status.value,
        summary=f"Created Purchase Order {po.order_number} ({currency} {total_amount} for {qty} {unit_label}).",
        metadata={"quotation_id": str(quotation_id) if quotation_id else None},
    )
    if payload.submit_immediately:
        create_notification(
            db,
            organization_id=supplier_org_id,
            notification_type="PO_SUBMITTED",
            title=f"New Purchase Order {po.order_number}",
            message=f"{buyer_org.name} submitted PO {po.order_number} ({currency} {total_amount} for {qty} {unit_label}).",
            reference_type="PURCHASE_ORDER",
            reference_id=po.id,
        )
    db.commit()

    reloaded = _load_po_with_access(db, po.id, caller)
    return _build_po_response(db, reloaded)


def transition_purchase_order(
    db: Session,
    po_id: UUID,
    payload: PurchaseOrderTransitionRequest,
    caller: CallerContext,
) -> PurchaseOrderResponse:
    """Enforce controlled PO state transitions and buyer/supplier role authorization."""
    po = _load_po_with_access(db, po_id, caller)
    target = payload.target_status
    allowed_party = _PO_TRANSITIONS.get((po.status, target))
    if allowed_party is None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_PO_TRANSITION",
            f"Transition from '{po.status.value}' to '{target.value}' is not permitted.",
        )

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_buyer = caller.organization_id == po.buyer_organization_id
    is_supplier = caller.organization_id == po.supplier_organization_id

    if not is_admin:
        if allowed_party == "BUYER" and not is_buyer:
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "BUYER_ROLE_REQUIRED_FOR_TRANSITION",
                f"Only the buyer organization can transition a PO to '{target.value}'.",
            )
        if allowed_party == "SUPPLIER" and not is_supplier:
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "SUPPLIER_ROLE_REQUIRED_FOR_TRANSITION",
                f"Only the supplier organization can transition a PO to '{target.value}'.",
            )
        if allowed_party == "BOTH" and not (is_buyer or is_supplier):
            raise AppException(status.HTTP_403_FORBIDDEN, "PO_PARTY_REQUIRED", "Only PO buyer or supplier can act.")

    now = datetime.now(timezone.utc)
    prev = po.status.value
    po.status = target

    if target == PurchaseOrderStatus.SUBMITTED:
        po.submitted_at = now
    elif target == PurchaseOrderStatus.ACKNOWLEDGED:
        po.acknowledged_at = now
    elif target == PurchaseOrderStatus.SHIPPED:
        po.shipped_at = now
        if payload.carrier_name:
            po.carrier_name = payload.carrier_name.strip()
        if payload.shipping_reference:
            po.shipping_reference = payload.shipping_reference.strip()
        if payload.expected_delivery_date:
            po.expected_delivery_date = payload.expected_delivery_date
    elif target == PurchaseOrderStatus.DELIVERED:
        po.delivered_at = now
    elif target == PurchaseOrderStatus.COMPLETED:
        po.completed_at = now
    elif target == PurchaseOrderStatus.CANCELLED:
        po.cancelled_at = now
        if payload.reason:
            po.cancellation_reason = payload.reason.strip()
    elif target == PurchaseOrderStatus.REJECTED:
        po.rejected_at = now
        if payload.reason:
            po.cancellation_reason = payload.reason.strip()

    summary = f"PO {po.order_number} transitioned from {prev} to {target.value}."
    if payload.reason:
        summary += f" Note: {payload.reason.strip()}"
    if payload.shipping_reference:
        summary += f" Tracking: {payload.shipping_reference.strip()}"

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type=f"PO_{target.value}",
        previous_status=prev,
        new_status=target.value,
        summary=summary,
        metadata={
            "carrier_name": payload.carrier_name,
            "shipping_reference": payload.shipping_reference,
        },
    )
    counterparty_org_id = (
        po.supplier_organization_id
        if caller.organization_id == po.buyer_organization_id
        else po.buyer_organization_id
    )
    create_notification(
        db,
        organization_id=counterparty_org_id,
        notification_type=f"PO_{target.value}",
        title=f"PO {po.order_number} updated to {target.value}",
        message=summary,
        reference_type="PURCHASE_ORDER",
        reference_id=po.id,
    )
    db.commit()
    reloaded = _load_po_with_access(db, po.id, caller)
    return _build_po_response(db, reloaded)


def get_purchase_order_detail(db: Session, po_id: UUID, caller: CallerContext) -> PurchaseOrderResponse:
    po = _load_po_with_access(db, po_id, caller)
    return _build_po_response(db, po)


def get_purchase_order_timeline(db: Session, po_id: UUID, caller: CallerContext) -> List[ProcurementEventResponse]:
    """Return combined chronological events from linked RFQ (if any) and Purchase Order."""
    po = _load_po_with_access(db, po_id, caller)
    filters = [
        (ProcurementEvent.entity_type == "PURCHASE_ORDER") & (ProcurementEvent.entity_id == po.id)
    ]
    if po.rfq_id is not None:
        filters.append((ProcurementEvent.entity_type == "RFQ") & (ProcurementEvent.entity_id == po.rfq_id))
    rows = db.execute(
        select(ProcurementEvent).where(or_(*filters)).order_by(ProcurementEvent.created_at.asc())
    ).scalars().all()
    return [ProcurementEventResponse.model_validate(r) for r in rows]


def list_purchase_orders(
    db: Session,
    caller: CallerContext,
    *,
    role_view: str = "all",
    status_filter: Optional[PurchaseOrderStatus] = None,
    page: int = 1,
    page_size: int = 20,
) -> PurchaseOrderListResponse:
    stmt = select(PurchaseOrder).options(
        selectinload(PurchaseOrder.buyer_organization),
        selectinload(PurchaseOrder.supplier_organization),
    )
    if caller.role != UserRole.NETWORK_ADMIN:
        if role_view == "buyer":
            stmt = stmt.where(PurchaseOrder.buyer_organization_id == caller.organization_id)
        elif role_view == "supplier":
            stmt = stmt.where(PurchaseOrder.supplier_organization_id == caller.organization_id)
        else:
            stmt = stmt.where(
                or_(
                    PurchaseOrder.buyer_organization_id == caller.organization_id,
                    PurchaseOrder.supplier_organization_id == caller.organization_id,
                )
            )
    if status_filter is not None:
        stmt = stmt.where(PurchaseOrder.status == status_filter)

    stmt = stmt.order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
    all_pos = list(db.execute(stmt).scalars().all())
    total_items = len(all_pos)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return PurchaseOrderListResponse(
        items=[_build_po_response(db, po) for po in all_pos[start : start + page_size]],
        total=total_items,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
