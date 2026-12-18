"""Shipment creation, dispatch, PO fulfilment summaries, and organization isolation (Checkpoint 7.3)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import (
    FulfilmentStatus,
    PurchaseOrderStatus,
    ShipmentMilestoneCode,
    ShipmentStatus,
    UserRole,
)
from app.modules.logistics.carriers import (
    get_carrier_adapter,
    validate_carrier_metadata,
    validate_tracking_reference,
)
from app.modules.logistics.inventory_reconciliation import (
    dispatch_stock_for_shipment_item,
    reserve_stock_for_shipment_item,
)
from app.modules.logistics.models import (
    Shipment,
    ShipmentItem,
    ShipmentMilestone,
    ShipmentTrackingEvent,
)
from app.modules.logistics.notification_helpers import notify_shipment_event
from app.modules.logistics.schemas import (
    BackorderCancelRequest,
    DeliveryConfirmationResponse,
    DeliveryExceptionResponse,
    EligiblePurchaseOrderListResponse,
    ManualTrackingUpdateRequest,
    PurchaseOrderFulfilmentResponse,
    PurchaseOrderItemResponse,
    ShipmentCreateRequest,
    ShipmentDispatchRequest,
    ShipmentItemResponse,
    ShipmentListResponse,
    ShipmentMilestoneResponse,
    ShipmentResponse,
    ShipmentTrackingEventResponse,
)
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.procurement_network.events import record_procurement_event
from app.modules.procurement_network.models import (
    PurchaseOrder,
    PurchaseOrderItem,
    Quotation,
)

ELIGIBLE_PO_STATUSES = {
    PurchaseOrderStatus.ACKNOWLEDGED,
    PurchaseOrderStatus.PROCESSING,
    PurchaseOrderStatus.SHIPPED,
}


def _generate_shipment_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"SHP-{stamp}-{uuid4().hex[:6].upper()}"


def _generate_tracking_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"PS-TRK-{stamp}-{uuid4().hex[:8].upper()}"


def ensure_po_items_present(db: Session, po: PurchaseOrder) -> List[PurchaseOrderItem]:
    """Ensure a PurchaseOrder has normalized PurchaseOrderItem rows (handles legacy POs cleanly)."""
    existing = list(
        db.execute(
            select(PurchaseOrderItem)
            .where(PurchaseOrderItem.purchase_order_id == po.id)
            .order_by(PurchaseOrderItem.line_number.asc())
        )
        .scalars()
        .all()
    )
    if existing:
        return existing

    src_inv_id: Optional[UUID] = None
    if po.quotation_id is not None:
        q = db.get(Quotation, po.quotation_id)
        if q is not None:
            src_inv_id = q.source_inventory_id

    item = PurchaseOrderItem(
        purchase_order_id=po.id,
        line_number=1,
        part_id=po.part_id,
        source_inventory_id=src_inv_id,
        part_number_snapshot=po.part_number_snapshot,
        part_name_snapshot=po.part_name_snapshot,
        ordered_quantity=po.quantity,
        unit=po.unit,
        unit_price=po.unit_price,
        condition=po.condition,
    )
    db.add(item)
    db.flush()
    return [item]


def recompute_po_fulfilment_status(db: Session, po: PurchaseOrder) -> FulfilmentStatus:
    """Recompute PurchaseOrder.fulfilment_status strictly from delivered/shipped/cancelled item quantities."""
    items = ensure_po_items_present(db, po)
    total_ordered = sum(i.ordered_quantity for i in items)
    total_cancelled = sum(i.cancelled_quantity for i in items)
    effective_ordered = max(0, total_ordered - total_cancelled)
    total_delivered = sum(i.delivered_quantity for i in items)
    total_shipped = sum(i.shipped_quantity for i in items)
    total_allocated = sum(i.allocated_quantity for i in items)

    if po.status in {PurchaseOrderStatus.CANCELLED, PurchaseOrderStatus.REJECTED} or effective_ordered == 0:
        new_fs = FulfilmentStatus.CANCELLED
    elif total_delivered >= effective_ordered:
        new_fs = FulfilmentStatus.FULFILLED
    elif total_delivered > 0 or total_shipped > 0 or total_allocated > 0:
        new_fs = FulfilmentStatus.PARTIALLY_FULFILLED
    else:
        new_fs = FulfilmentStatus.UNFULFILLED

    po.fulfilment_status = new_fs
    return new_fs


def build_shipment_response(db: Session, shipment: Shipment) -> ShipmentResponse:
    """Serialize a Shipment with sanitized POD and item snapshots."""
    po = shipment.purchase_order or db.get(PurchaseOrder, shipment.purchase_order_id)
    sup_org = shipment.supplier_organization or db.get(Organization, shipment.supplier_organization_id)
    buyer_org = shipment.buyer_organization or db.get(Organization, shipment.buyer_organization_id)

    po_item_ids = [si.purchase_order_item_id for si in shipment.items]
    po_items_map: Dict[UUID, PurchaseOrderItem] = (
        {
            pi.id: pi
            for pi in db.execute(
                select(PurchaseOrderItem).where(PurchaseOrderItem.id.in_(po_item_ids))
            )
            .scalars()
            .all()
        }
        if po_item_ids
        else {}
    )

    items_out: List[ShipmentItemResponse] = []
    for si in shipment.items:
        pi = po_items_map.get(si.purchase_order_item_id)
        items_out.append(
            ShipmentItemResponse(
                id=si.id,
                shipment_id=si.shipment_id,
                purchase_order_item_id=si.purchase_order_item_id,
                part_id=si.part_id,
                source_inventory_id=si.source_inventory_id,
                part_number_snapshot=pi.part_number_snapshot if pi else None,
                part_name_snapshot=pi.part_name_snapshot if pi else None,
                shipped_quantity=si.shipped_quantity,
                delivered_quantity=si.delivered_quantity,
                unit=si.unit,
            )
        )

    pod_out: Optional[DeliveryConfirmationResponse] = None
    if shipment.delivery_confirmation is not None:
        pod = shipment.delivery_confirmation
        pod_out = DeliveryConfirmationResponse(
            id=pod.id,
            shipment_id=pod.shipment_id,
            confirmed_by_user_id=pod.confirmed_by_user_id,
            confirmed_by_org_id=pod.confirmed_by_org_id,
            recipient_name=pod.recipient_name,
            confirmed_at=pod.confirmed_at,
            delivery_notes=pod.delivery_notes,
            proof_reference=pod.proof_reference,
            has_proof_document=bool(pod.proof_storage_key),
            confirmation_source=pod.confirmation_source,
            verified_condition=pod.verified_condition,
            created_at=pod.created_at,
        )

    return ShipmentResponse(
        id=shipment.id,
        shipment_number=shipment.shipment_number,
        purchase_order_id=shipment.purchase_order_id,
        order_number=po.order_number if po else "",
        supplier_organization_id=shipment.supplier_organization_id,
        supplier_organization_name=sup_org.name if sup_org else "Verified Supplier",
        buyer_organization_id=shipment.buyer_organization_id,
        buyer_organization_name=buyer_org.name if buyer_org else "Buyer Organization",
        created_by_user_id=shipment.created_by_user_id,
        status=shipment.status,
        carrier_code=shipment.carrier_code,
        carrier_name=shipment.carrier_name,
        tracking_number=shipment.tracking_number,
        carrier_tracking_number=shipment.carrier_tracking_number,
        carrier_metadata=shipment.carrier_metadata or {},
        origin_city=shipment.origin_city,
        origin_state=shipment.origin_state,
        origin_country=shipment.origin_country,
        destination_city=shipment.destination_city,
        destination_state=shipment.destination_state,
        destination_country=shipment.destination_country,
        destination_address=shipment.destination_address,
        notes=shipment.notes,
        dispatched_at=shipment.dispatched_at,
        estimated_delivery_date=shipment.estimated_delivery_date,
        actual_delivery_date=shipment.actual_delivery_date,
        cancelled_at=shipment.cancelled_at,
        cancellation_reason=shipment.cancellation_reason,
        created_at=shipment.created_at,
        updated_at=shipment.updated_at,
        items=items_out,
        tracking_events=[
            ShipmentTrackingEventResponse.model_validate(e) for e in shipment.tracking_events
        ],
        milestones=[ShipmentMilestoneResponse.model_validate(m) for m in shipment.milestones],
        delivery_confirmation=pod_out,
        exceptions=[DeliveryExceptionResponse.model_validate(ex) for ex in shipment.exceptions],
    )


def _load_shipment_with_access(db: Session, shipment_id: UUID, caller: CallerContext) -> Shipment:
    stmt = (
        select(Shipment)
        .options(
            selectinload(Shipment.items),
            selectinload(Shipment.tracking_events),
            selectinload(Shipment.milestones),
            selectinload(Shipment.delivery_confirmation),
            selectinload(Shipment.exceptions),
            selectinload(Shipment.purchase_order),
            selectinload(Shipment.supplier_organization),
            selectinload(Shipment.buyer_organization),
        )
        .where(Shipment.id == shipment_id)
    )
    shipment = db.execute(stmt).scalar_one_or_none()
    if shipment is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "SHIPMENT_NOT_FOUND", "Shipment not found.")

    if caller.role != UserRole.NETWORK_ADMIN and caller.organization_id not in {
        shipment.supplier_organization_id,
        shipment.buyer_organization_id,
    }:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SHIPMENT_ACCESS_DENIED",
            "You do not have permission to access this shipment.",
        )
    return shipment


def build_po_fulfilment_summary(db: Session, po: PurchaseOrder) -> PurchaseOrderFulfilmentResponse:
    """Compute item-level and shipment-level fulfilment progress for a PurchaseOrder."""
    items = ensure_po_items_present(db, po)
    buyer_org = po.buyer_organization or db.get(Organization, po.buyer_organization_id)
    sup_org = po.supplier_organization or db.get(Organization, po.supplier_organization_id)

    shipments = list(
        db.execute(
            select(Shipment)
            .options(
                selectinload(Shipment.items),
                selectinload(Shipment.tracking_events),
                selectinload(Shipment.milestones),
                selectinload(Shipment.delivery_confirmation),
                selectinload(Shipment.exceptions),
                selectinload(Shipment.purchase_order),
                selectinload(Shipment.supplier_organization),
                selectinload(Shipment.buyer_organization),
            )
            .where(Shipment.purchase_order_id == po.id)
            .order_by(Shipment.created_at.desc())
        )
        .scalars()
        .all()
    )

    total_ordered = sum(i.ordered_quantity for i in items)
    total_allocated = sum(i.allocated_quantity for i in items)
    total_shipped = sum(i.shipped_quantity for i in items)
    total_delivered = sum(i.delivered_quantity for i in items)
    total_cancelled = sum(i.cancelled_quantity for i in items)
    total_returned = sum(i.returned_quantity for i in items)
    total_outstanding = sum(i.outstanding_quantity for i in items)
    effective_ordered = max(1, total_ordered - total_cancelled)
    pct = min(100.0, round((total_delivered / effective_ordered) * 100.0, 2))
    is_fully = total_delivered >= max(0, total_ordered - total_cancelled) and total_ordered > total_cancelled
    is_partial = not is_fully and (total_delivered > 0 or total_shipped > 0 or total_allocated > 0)
    is_backordered = total_outstanding > 0 and (total_shipped > 0 or total_delivered > 0 or total_allocated > 0)

    return PurchaseOrderFulfilmentResponse(
        purchase_order_id=po.id,
        order_number=po.order_number,
        po_status=po.status,
        fulfilment_status=po.fulfilment_status,
        supplier_organization_id=po.supplier_organization_id,
        supplier_organization_name=sup_org.name if sup_org else "Verified Supplier",
        buyer_organization_id=po.buyer_organization_id,
        buyer_organization_name=buyer_org.name if buyer_org else "Buyer Organization",
        total_ordered_quantity=total_ordered,
        total_allocated_quantity=total_allocated,
        total_shipped_quantity=total_shipped,
        total_delivered_quantity=total_delivered,
        total_cancelled_quantity=total_cancelled,
        total_returned_quantity=total_returned,
        total_outstanding_quantity=total_outstanding,
        backordered_quantity=total_outstanding if is_backordered else 0,
        is_backordered=is_backordered,
        fulfilment_percentage=pct,
        is_partially_fulfilled=is_partial,
        is_fully_fulfilled=is_fully,
        items=[PurchaseOrderItemResponse.model_validate(i) for i in items],
        shipments=[build_shipment_response(db, s) for s in shipments],
    )


def cancel_po_backorder(
    db: Session,
    po_id: UUID,
    payload: BackorderCancelRequest,
    caller: CallerContext,
) -> PurchaseOrderFulfilmentResponse:
    """Cancel remaining backordered/unshipped units on a PO line without affecting dispatched shipments."""
    po = db.execute(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.buyer_organization), selectinload(PurchaseOrder.supplier_organization))
        .where(PurchaseOrder.id == po_id)
    ).scalar_one_or_none()
    if po is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "PO_NOT_FOUND", "Purchase order not found.")

    if caller.role != UserRole.NETWORK_ADMIN and caller.organization_id not in {
        po.buyer_organization_id,
        po.supplier_organization_id,
    }:
        raise AppException(status.HTTP_403_FORBIDDEN, "PO_ACCESS_DENIED", "Access denied for this purchase order.")

    po_items = ensure_po_items_present(db, po)
    if payload.purchase_order_item_id is None:
        if len(po_items) != 1:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "PO_ITEM_ID_REQUIRED",
                "Specify purchase_order_item_id when PO has multiple items.",
            )
        target_item = po_items[0]
    else:
        target_item = next((i for i in po_items if i.id == payload.purchase_order_item_id), None)
        if target_item is None:
            raise AppException(status.HTTP_422_UNPROCESSABLE_ENTITY, "ITEM_NOT_IN_PO", "Item does not belong to this PO.")

    if payload.cancel_quantity > target_item.outstanding_quantity:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "CANCEL_EXCEEDS_OUTSTANDING",
            f"Cannot cancel {payload.cancel_quantity} unit(s); only {target_item.outstanding_quantity} outstanding unallocated units remain.",
        )

    target_item.cancelled_quantity += payload.cancel_quantity
    fs = recompute_po_fulfilment_status(db, po)
    if fs == FulfilmentStatus.FULFILLED and po.status in {
        PurchaseOrderStatus.ACKNOWLEDGED,
        PurchaseOrderStatus.PROCESSING,
        PurchaseOrderStatus.SHIPPED,
    }:
        po.status = PurchaseOrderStatus.DELIVERED
        po.delivered_at = po.delivered_at or datetime.now(timezone.utc)
    elif fs == FulfilmentStatus.CANCELLED and po.status in {
        PurchaseOrderStatus.ACKNOWLEDGED,
        PurchaseOrderStatus.PROCESSING,
    }:
        po.status = PurchaseOrderStatus.CANCELLED
        po.cancelled_at = po.cancelled_at or datetime.now(timezone.utc)

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="PO_BACKORDER_CANCELLED",
        previous_status=None,
        new_status=fs.value,
        summary=f"Cancelled {payload.cancel_quantity} backordered unit(s) on {po.order_number}."
        + (f" Reason: {payload.reason}" if payload.reason else ""),
        metadata={"purchase_order_item_id": str(target_item.id), "cancelled_qty": payload.cancel_quantity},
    )
    db.commit()
    return build_po_fulfilment_summary(db, po)


def get_po_fulfilment(db: Session, po_id: UUID, caller: CallerContext) -> PurchaseOrderFulfilmentResponse:
    """Retrieve PO fulfilment progress with buyer/supplier organization isolation."""
    po = db.execute(
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.buyer_organization), selectinload(PurchaseOrder.supplier_organization))
        .where(PurchaseOrder.id == po_id)
    ).scalar_one_or_none()
    if po is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "PO_NOT_FOUND", "Purchase order not found.")
    if caller.role != UserRole.NETWORK_ADMIN and caller.organization_id not in {
        po.buyer_organization_id,
        po.supplier_organization_id,
    }:
        raise AppException(status.HTTP_403_FORBIDDEN, "PO_ACCESS_DENIED", "Access denied for this purchase order.")
    return build_po_fulfilment_summary(db, po)


def list_eligible_purchase_orders(
    db: Session,
    caller: CallerContext,
    *,
    page: int = 1,
    page_size: int = 20,
) -> EligiblePurchaseOrderListResponse:
    """List supplier's Purchase Orders eligible for creating new/partial shipments."""
    stmt = (
        select(PurchaseOrder)
        .options(selectinload(PurchaseOrder.buyer_organization), selectinload(PurchaseOrder.supplier_organization))
        .where(PurchaseOrder.status.in_(ELIGIBLE_PO_STATUSES))
        .order_by(PurchaseOrder.created_at.desc(), PurchaseOrder.id.desc())
    )
    if caller.role != UserRole.NETWORK_ADMIN:
        stmt = stmt.where(PurchaseOrder.supplier_organization_id == caller.organization_id)

    all_pos = list(db.execute(stmt).scalars().all())
    eligible_summaries: List[PurchaseOrderFulfilmentResponse] = []
    for po in all_pos:
        summary = build_po_fulfilment_summary(db, po)
        if summary.total_outstanding_quantity > 0:
            eligible_summaries.append(summary)

    total = len(eligible_summaries)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return EligiblePurchaseOrderListResponse(
        items=eligible_summaries[start : start + page_size],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def _execute_dispatch_in_tx(
    db: Session,
    shipment: Shipment,
    *,
    actor_user_id: UUID,
    actor_org_id: UUID,
    carrier_code: Optional[str] = None,
    carrier_name: Optional[str] = None,
    carrier_tracking_number: Optional[str] = None,
    estimated_delivery_date: Optional[datetime] = None,
    location_text: Optional[str] = None,
    notes: Optional[str] = None,
) -> None:
    now = datetime.now(timezone.utc)
    if carrier_code:
        shipment.carrier_code = carrier_code.strip().upper()
    if carrier_name is not None:
        shipment.carrier_name = carrier_name.strip() if carrier_name else None
    if carrier_tracking_number is not None:
        shipment.carrier_tracking_number = carrier_tracking_number.strip() if carrier_tracking_number else None
    if estimated_delivery_date is not None:
        shipment.estimated_delivery_date = estimated_delivery_date

    po = db.get(PurchaseOrder, shipment.purchase_order_id)
    for si in shipment.items:
        po_item = db.get(PurchaseOrderItem, si.purchase_order_item_id)
        if po_item is not None:
            dispatch_stock_for_shipment_item(
                db,
                po_item=po_item,
                ship_item=si,
                actor_user_id=actor_user_id,
            )
            po_item.allocated_quantity = max(0, po_item.allocated_quantity - si.shipped_quantity)
            po_item.shipped_quantity += si.shipped_quantity

    prev_status = shipment.status.value
    shipment.status = ShipmentStatus.DISPATCHED
    shipment.dispatched_at = now

    desc = notes.strip() if notes and notes.strip() else f"Shipment {shipment.shipment_number} dispatched ({shipment.carrier_name or shipment.carrier_code})."
    db.add(
        ShipmentTrackingEvent(
            shipment_id=shipment.id,
            actor_user_id=actor_user_id,
            event_type="SHIPMENT_DISPATCHED",
            status=ShipmentStatus.DISPATCHED,
            milestone_code=ShipmentMilestoneCode.DISPATCHED,
            description=desc,
            location_text=location_text.strip() if location_text else shipment.origin_city,
            source="SUPPLIER_MANUAL",
            event_timestamp=now,
        )
    )
    db.add(
        ShipmentMilestone(
            shipment_id=shipment.id,
            milestone_code=ShipmentMilestoneCode.DISPATCHED,
            title="Shipment Dispatched",
            notes=desc,
            location_text=location_text.strip() if location_text else shipment.origin_city,
            occurred_at=now,
            recorded_by_user_id=actor_user_id,
        )
    )

    if po is not None:
        if po.status in {PurchaseOrderStatus.ACKNOWLEDGED, PurchaseOrderStatus.PROCESSING}:
            po.status = PurchaseOrderStatus.SHIPPED
            po.shipped_at = po.shipped_at or now
        if shipment.carrier_name and not po.carrier_name:
            po.carrier_name = shipment.carrier_name
        po.shipping_reference = shipment.carrier_tracking_number or shipment.tracking_number
        recompute_po_fulfilment_status(db, po)

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=shipment.purchase_order_id,
        organization_id=actor_org_id,
        actor_user_id=actor_user_id,
        event_type="SHIPMENT_DISPATCHED",
        previous_status=prev_status,
        new_status=ShipmentStatus.DISPATCHED.value,
        summary=f"Dispatched shipment {shipment.shipment_number} (Tracking: {shipment.tracking_number}).",
        metadata={"shipment_id": str(shipment.id), "tracking_number": shipment.tracking_number},
    )
    notify_shipment_event(
        db,
        organization_id=shipment.buyer_organization_id,
        shipment_id=shipment.id,
        notification_type="SHIPMENT_DISPATCHED",
        title=f"Shipment {shipment.shipment_number} Dispatched",
        message=f"Shipment {shipment.shipment_number} has been dispatched via {shipment.carrier_name or shipment.carrier_code} (Tracking: {shipment.tracking_number}).",
    )


def create_shipment(
    db: Session,
    payload: ShipmentCreateRequest,
    caller: CallerContext,
) -> ShipmentResponse:
    """Transactionally create a Shipment, reserve allocated inventory, and optionally dispatch."""
    if payload.idempotency_key:
        existing = db.execute(
            select(Shipment)
            .options(
                selectinload(Shipment.items),
                selectinload(Shipment.tracking_events),
                selectinload(Shipment.milestones),
                selectinload(Shipment.delivery_confirmation),
                selectinload(Shipment.exceptions),
                selectinload(Shipment.purchase_order),
                selectinload(Shipment.supplier_organization),
                selectinload(Shipment.buyer_organization),
            )
            .where(
                Shipment.supplier_organization_id == caller.organization_id,
                Shipment.idempotency_key == payload.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return build_shipment_response(db, existing)

    po = db.get(PurchaseOrder, payload.purchase_order_id)
    if po is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "PO_NOT_FOUND", "Purchase order not found.")

    if caller.role != UserRole.NETWORK_ADMIN and po.supplier_organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_OWNER_REQUIRED",
            "Only the supplying organization can create shipments for this Purchase Order.",
        )

    if po.status not in ELIGIBLE_PO_STATUSES:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "PO_NOT_ELIGIBLE_FOR_SHIPMENT",
            f"Cannot create shipment for Purchase Order in status '{po.status.value}'; PO must be ACKNOWLEDGED, PROCESSING, or SHIPPED.",
        )

    po_items = ensure_po_items_present(db, po)
    po_items_by_id: Dict[UUID, PurchaseOrderItem] = {i.id: i for i in po_items}

    resolved_allocations: List[tuple[PurchaseOrderItem, int]] = []
    for item_in in payload.items:
        if item_in.purchase_order_item_id is None:
            if len(po_items) != 1:
                raise AppException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PO_ITEM_ID_REQUIRED",
                    "purchase_order_item_id is required when a Purchase Order has multiple items.",
                )
            po_item = po_items[0]
        else:
            po_item = po_items_by_id.get(item_in.purchase_order_item_id)
            if po_item is None:
                raise AppException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "ITEM_NOT_IN_PO",
                    f"Purchase order item '{item_in.purchase_order_item_id}' does not belong to Purchase Order '{po.id}'.",
                )
        if item_in.quantity > po_item.outstanding_quantity:
            raise AppException(
                status.HTTP_409_CONFLICT,
                "QUANTITY_EXCEEDS_OUTSTANDING",
                f"Requested shipment quantity ({item_in.quantity}) exceeds remaining outstanding quantity ({po_item.outstanding_quantity}) for item '{po_item.part_name_snapshot}'.",
            )
        resolved_allocations.append((po_item, item_in.quantity))

    # Detect duplicate item lines if one omitted purchase_order_item_id
    if len({pi.id for pi, _ in resolved_allocations}) != len(resolved_allocations):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "DUPLICATE_PO_ITEM",
            "A Purchase Order item cannot appear twice in the same shipment.",
        )

    sup_org = db.get(Organization, po.supplier_organization_id)
    now = datetime.now(timezone.utc)
    validated_ref = validate_tracking_reference(payload.carrier_tracking_number)
    validated_meta = validate_carrier_metadata(payload.carrier_metadata)
    adapter = get_carrier_adapter(payload.carrier_code)

    shipment = Shipment(
        shipment_number=_generate_shipment_number(),
        purchase_order_id=po.id,
        supplier_organization_id=po.supplier_organization_id,
        buyer_organization_id=po.buyer_organization_id,
        created_by_user_id=caller.user_id,
        status=ShipmentStatus.CREATED,
        carrier_code=adapter.carrier_code,
        carrier_name=payload.carrier_name.strip() if payload.carrier_name else adapter.display_name,
        tracking_number=_generate_tracking_number(),
        carrier_tracking_number=validated_ref,
        carrier_metadata=validated_meta,
        origin_city=sup_org.city if sup_org else None,
        origin_state=sup_org.state if sup_org else None,
        origin_country=sup_org.country if sup_org else None,
        destination_city=po.delivery_city,
        destination_state=po.delivery_state,
        destination_country=po.delivery_country,
        destination_address=po.delivery_address,
        notes=payload.notes.strip() if payload.notes else None,
        estimated_delivery_date=payload.estimated_delivery_date,
        idempotency_key=payload.idempotency_key,
    )
    db.add(shipment)
    db.flush()

    created_items: List[ShipmentItem] = []
    for po_item, qty in resolved_allocations:
        si = ShipmentItem(
            shipment_id=shipment.id,
            purchase_order_item_id=po_item.id,
            part_id=po_item.part_id,
            source_inventory_id=po_item.source_inventory_id,
            shipped_quantity=qty,
            delivered_quantity=0,
            unit=po_item.unit,
        )
        db.add(si)
        db.flush()
        reserve_stock_for_shipment_item(
            db,
            po_item=po_item,
            ship_item=si,
            actor_user_id=caller.user_id,
        )
        po_item.allocated_quantity += qty
        created_items.append(si)

    db.add(
        ShipmentTrackingEvent(
            shipment_id=shipment.id,
            actor_user_id=caller.user_id,
            event_type="SHIPMENT_CREATED",
            status=ShipmentStatus.CREATED,
            milestone_code=ShipmentMilestoneCode.CREATED,
            description=f"Shipment {shipment.shipment_number} created for {po.order_number}.",
            location_text=shipment.origin_city,
            source="SUPPLIER_MANUAL",
            event_timestamp=now,
        )
    )
    db.add(
        ShipmentMilestone(
            shipment_id=shipment.id,
            milestone_code=ShipmentMilestoneCode.CREATED,
            title="Shipment Created",
            notes=f"Allocated {sum(q for _, q in resolved_allocations)} unit(s).",
            location_text=shipment.origin_city,
            occurred_at=now,
            recorded_by_user_id=caller.user_id,
        )
    )

    if po.status == PurchaseOrderStatus.ACKNOWLEDGED:
        po.status = PurchaseOrderStatus.PROCESSING

    recompute_po_fulfilment_status(db, po)

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=po.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="SHIPMENT_CREATED",
        previous_status=None,
        new_status=ShipmentStatus.CREATED.value,
        summary=f"Created shipment {shipment.shipment_number} against {po.order_number}.",
        metadata={"shipment_id": str(shipment.id), "tracking_number": shipment.tracking_number},
    )
    notify_shipment_event(
        db,
        organization_id=shipment.buyer_organization_id,
        shipment_id=shipment.id,
        notification_type="SHIPMENT_CREATED",
        title=f"Shipment {shipment.shipment_number} Created",
        message=f"Supplier created shipment {shipment.shipment_number} (Tracking: {shipment.tracking_number}) for Purchase Order {po.order_number}.",
    )

    db.flush()
    db.refresh(shipment)
    # Attach freshly created items so dispatch can iterate without stale relationship cache
    shipment = _load_shipment_with_access(db, shipment.id, caller)

    if payload.dispatch_immediately:
        _execute_dispatch_in_tx(
            db,
            shipment,
            actor_user_id=caller.user_id,
            actor_org_id=caller.organization_id,
            carrier_code=payload.carrier_code,
            carrier_name=payload.carrier_name,
            carrier_tracking_number=payload.carrier_tracking_number,
            estimated_delivery_date=payload.estimated_delivery_date,
            location_text=shipment.origin_city,
            notes=payload.notes,
        )

    db.commit()
    reloaded = _load_shipment_with_access(db, shipment.id, caller)
    return build_shipment_response(db, reloaded)


def dispatch_shipment(
    db: Session,
    shipment_id: UUID,
    payload: ShipmentDispatchRequest,
    caller: CallerContext,
) -> ShipmentResponse:
    """Dispatch a CREATED or READY_FOR_DISPATCH shipment atomically."""
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    if caller.role != UserRole.NETWORK_ADMIN and shipment.supplier_organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_OWNER_REQUIRED",
            "Only the supplying organization can dispatch this shipment.",
        )

    if shipment.status not in {ShipmentStatus.CREATED, ShipmentStatus.READY_FOR_DISPATCH}:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_SHIPMENT_TRANSITION",
            f"Cannot dispatch shipment from status '{shipment.status.value}'.",
        )

    _execute_dispatch_in_tx(
        db,
        shipment,
        actor_user_id=caller.user_id,
        actor_org_id=caller.organization_id,
        carrier_code=payload.carrier_code,
        carrier_name=payload.carrier_name,
        carrier_tracking_number=payload.carrier_tracking_number,
        estimated_delivery_date=payload.estimated_delivery_date,
        location_text=payload.location_text,
        notes=payload.notes,
    )
    db.commit()
    reloaded = _load_shipment_with_access(db, shipment.id, caller)
    return build_shipment_response(db, reloaded)


def get_shipment_detail(db: Session, shipment_id: UUID, caller: CallerContext) -> ShipmentResponse:
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    return build_shipment_response(db, shipment)


def add_manual_tracking_event(
    db: Session,
    shipment_id: UUID,
    payload: ManualTrackingUpdateRequest,
    caller: CallerContext,
) -> ShipmentResponse:
    """Record a standardized carrier-adapter tracking update without mutating terminal states."""
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    if caller.role != UserRole.NETWORK_ADMIN and shipment.supplier_organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_OWNER_REQUIRED",
            "Only the supplying organization can push carrier tracking updates.",
        )

    if payload.idempotency_key:
        dup = db.execute(
            select(ShipmentTrackingEvent.id).where(
                ShipmentTrackingEvent.shipment_id == shipment.id,
                ShipmentTrackingEvent.idempotency_key == payload.idempotency_key,
            )
        ).first()
        if dup is not None:
            return build_shipment_response(db, shipment)

    if payload.carrier_tracking_number is not None:
        shipment.carrier_tracking_number = validate_tracking_reference(payload.carrier_tracking_number)

    adapter = get_carrier_adapter(shipment.carrier_code)
    std_event = adapter.normalize_manual_update(
        shipment_status=shipment.status,
        description=payload.description,
        location_text=payload.location_text,
        event_timestamp=payload.event_timestamp,
        carrier_tracking_number=shipment.carrier_tracking_number,
    )
    db.add(
        ShipmentTrackingEvent(
            shipment_id=shipment.id,
            actor_user_id=caller.user_id,
            event_type=std_event.event_type,
            status=std_event.status,
            milestone_code=std_event.milestone_code,
            description=std_event.description,
            location_text=std_event.location_text,
            source=std_event.source,
            event_timestamp=std_event.event_timestamp,
            raw_payload=std_event.raw_payload,
            idempotency_key=payload.idempotency_key,
        )
    )
    db.commit()
    reloaded = _load_shipment_with_access(db, shipment.id, caller)
    return build_shipment_response(db, reloaded)


def list_shipments(
    db: Session,
    caller: CallerContext,
    *,
    role_view: str = "all",
    status_filter: Optional[ShipmentStatus] = None,
    purchase_order_id: Optional[UUID] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> ShipmentListResponse:
    stmt = select(Shipment).options(
        selectinload(Shipment.items),
        selectinload(Shipment.tracking_events),
        selectinload(Shipment.milestones),
        selectinload(Shipment.delivery_confirmation),
        selectinload(Shipment.exceptions),
        selectinload(Shipment.purchase_order),
        selectinload(Shipment.supplier_organization),
        selectinload(Shipment.buyer_organization),
    )
    if caller.role != UserRole.NETWORK_ADMIN:
        if role_view == "supplier":
            stmt = stmt.where(Shipment.supplier_organization_id == caller.organization_id)
        elif role_view == "buyer":
            stmt = stmt.where(Shipment.buyer_organization_id == caller.organization_id)
        else:
            stmt = stmt.where(
                or_(
                    Shipment.supplier_organization_id == caller.organization_id,
                    Shipment.buyer_organization_id == caller.organization_id,
                )
            )
    if status_filter is not None:
        stmt = stmt.where(Shipment.status == status_filter)
    if purchase_order_id is not None:
        stmt = stmt.where(Shipment.purchase_order_id == purchase_order_id)
    if q and q.strip():
        pat = f"%{q.strip().lower()}%"
        from sqlalchemy import func
        stmt = stmt.where(
            or_(
                func.lower(Shipment.shipment_number).like(pat),
                func.lower(Shipment.tracking_number).like(pat),
                func.lower(func.coalesce(Shipment.carrier_tracking_number, "")).like(pat),
                func.lower(func.coalesce(Shipment.carrier_name, "")).like(pat),
            )
        )

    stmt = stmt.order_by(Shipment.created_at.desc(), Shipment.id.desc())
    all_rows = list(db.execute(stmt).scalars().all())
    total = len(all_rows)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return ShipmentListResponse(
        items=[build_shipment_response(db, s) for s in all_rows[start : start + page_size]],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
