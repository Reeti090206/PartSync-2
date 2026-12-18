"""Buyer RFQ lifecycle, supplier targeting, validation, and isolation rules (Checkpoint 6.6)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import (
    InventoryVerificationStatus,
    OrgType,
    RFQStatus,
    RFQTargetStatus,
    UserRole,
    VerificationStatus,
)
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.notifications.service import create_notification
from app.modules.procurement_network.events import record_procurement_event
from app.modules.procurement_network.models import ProcurementEvent, RFQ, RFQTarget
from app.modules.procurement_network.schemas import (
    ProcurementEventResponse,
    RFQActionNoteRequest,
    RFQCreateRequest,
    RFQListResponse,
    RFQResponse,
    RFQTargetResponse,
)

SUPPLIER_ELIGIBLE_ORG_TYPES = {OrgType.SUPPLIER, OrgType.REPAIR_SHOP, OrgType.FACTORY}

_ALLOWED_RFQ_CANCEL_STATUSES = {RFQStatus.DRAFT, RFQStatus.SENT, RFQStatus.RESPONSES_RECEIVED}
_ALLOWED_RFQ_CLOSE_STATUSES = {RFQStatus.SENT, RFQStatus.RESPONSES_RECEIVED}


def _generate_rfq_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    suffix = uuid4().hex[:6].upper()
    return f"RFQ-{stamp}-{suffix}"


def _build_rfq_response(
    db: Session,
    rfq: RFQ,
    *,
    viewer_org_id: Optional[UUID] = None,
    is_admin: bool = False,
) -> RFQResponse:
    buyer_org = rfq.buyer_organization or db.get(Organization, rfq.buyer_organization_id)
    buyer_name = buyer_org.name if buyer_org else "Buyer Organization"

    # If a supplier views this RFQ, only show THAT supplier's own target row (protecting competing suppliers!)
    visible_targets: List[RFQTargetResponse] = []
    is_buyer_or_admin = is_admin or (viewer_org_id is not None and viewer_org_id == rfq.buyer_organization_id)
    for target in rfq.targets:
        if not is_buyer_or_admin and target.supplier_organization_id != viewer_org_id:
            continue
        sup_org = target.supplier_organization or db.get(Organization, target.supplier_organization_id)
        visible_targets.append(
            RFQTargetResponse(
                id=target.id,
                supplier_organization_id=target.supplier_organization_id,
                supplier_name=sup_org.name if sup_org else "Verified Supplier",
                supplier_city=sup_org.city if sup_org else None,
                supplier_state=sup_org.state if sup_org else None,
                source_inventory_id=target.source_inventory_id,
                target_status=target.target_status,
                invited_at=target.invited_at,
                responded_at=target.responded_at,
                supplier_notes=target.supplier_notes,
            )
        )

    events_stmt = (
        select(ProcurementEvent)
        .where(ProcurementEvent.entity_type == "RFQ", ProcurementEvent.entity_id == rfq.id)
        .order_by(ProcurementEvent.created_at.asc())
    )
    events = [ProcurementEventResponse.model_validate(e) for e in db.execute(events_stmt).scalars().all()]

    return RFQResponse(
        id=rfq.id,
        rfq_number=rfq.rfq_number,
        buyer_organization_id=rfq.buyer_organization_id,
        buyer_organization_name=buyer_name,
        created_by_user_id=rfq.created_by_user_id,
        part_id=rfq.part_id,
        requested_part_number=rfq.requested_part_number,
        requested_part_name=rfq.requested_part_name,
        requested_manufacturer=rfq.requested_manufacturer,
        required_quantity=rfq.required_quantity,
        unit=rfq.unit,
        required_delivery_date=rfq.required_delivery_date,
        delivery_city=rfq.delivery_city,
        delivery_state=rfq.delivery_state,
        delivery_country=rfq.delivery_country,
        technical_notes=rfq.technical_notes,
        urgency=rfq.urgency,
        status=rfq.status,
        expires_at=rfq.expires_at,
        sent_at=rfq.sent_at,
        closed_at=rfq.closed_at,
        selected_quotation_id=rfq.selected_quotation_id,
        created_at=rfq.created_at,
        updated_at=rfq.updated_at,
        targets=visible_targets,
        events=events,
    )


def _load_rfq_for_access(db: Session, rfq_id: UUID, caller: CallerContext) -> tuple[RFQ, bool]:
    stmt = (
        select(RFQ)
        .options(selectinload(RFQ.targets), selectinload(RFQ.buyer_organization))
        .where(RFQ.id == rfq_id)
    )
    rfq = db.execute(stmt).scalar_one_or_none()
    if rfq is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "RFQ_NOT_FOUND", "RFQ not found.")

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_buyer = rfq.buyer_organization_id == caller.organization_id
    is_targeted_supplier = any(
        t.supplier_organization_id == caller.organization_id for t in rfq.targets
    ) and rfq.status != RFQStatus.DRAFT

    if not (is_admin or is_buyer or is_targeted_supplier):
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "RFQ_ACCESS_DENIED",
            "You do not have permission to access this RFQ.",
        )
    return rfq, is_buyer


def create_rfq(db: Session, payload: RFQCreateRequest, caller: CallerContext) -> RFQResponse:
    """Create a buyer RFQ (Draft or Sent) deriving buyer_organization_id strictly from JWT."""
    now = datetime.now(timezone.utc)

    # Idempotency check scoped strictly to caller's buyer organization
    if payload.idempotency_key:
        existing = db.execute(
            select(RFQ)
            .options(selectinload(RFQ.targets), selectinload(RFQ.buyer_organization))
            .where(
                RFQ.buyer_organization_id == caller.organization_id,
                RFQ.idempotency_key == payload.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return _build_rfq_response(
                db, existing, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
            )

    buyer_org = db.get(Organization, caller.organization_id)
    if buyer_org is None or buyer_org.verification_status != VerificationStatus.VERIFIED:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "VERIFIED_ORGANIZATION_REQUIRED",
            "Your organization must be verified before creating procurement RFQs.",
        )

    if payload.expires_at is not None:
        exp = payload.expires_at if payload.expires_at.tzinfo else payload.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_EXPIRY_TIMESTAMP",
                "RFQ expires_at must be in the future.",
            )

    part_obj: Optional[Part] = None
    if payload.part_id is not None:
        part_obj = db.get(Part, payload.part_id)
        if part_obj is None:
            raise AppException(status.HTTP_404_NOT_FOUND, "PART_NOT_FOUND", "Referenced canonical part was not found.")

    resolved_part_number = (
        payload.requested_part_number.strip()
        if payload.requested_part_number and payload.requested_part_number.strip()
        else (part_obj.canonical_part_number if part_obj else None)
    )
    resolved_part_name = (
        payload.requested_part_name.strip()
        if payload.requested_part_name and payload.requested_part_name.strip()
        else (part_obj.name if part_obj else "")
    )
    resolved_mfg = (
        payload.requested_manufacturer.strip()
        if payload.requested_manufacturer and payload.requested_manufacturer.strip()
        else (part_obj.manufacturer if part_obj else None)
    )

    # Batch-validate all targeted suppliers
    supplier_ids = [t.supplier_organization_id for t in payload.targets]
    orgs_by_id: Dict[UUID, Organization] = {
        o.id: o
        for o in db.execute(select(Organization).where(Organization.id.in_(supplier_ids))).scalars().all()
    }
    inv_ids = [t.source_inventory_id for t in payload.targets if t.source_inventory_id is not None]
    inv_by_id: Dict[UUID, Inventory] = (
        {
            i.id: i
            for i in db.execute(select(Inventory).where(Inventory.id.in_(inv_ids))).scalars().all()
        }
        if inv_ids
        else {}
    )

    for target_in in payload.targets:
        if target_in.supplier_organization_id == caller.organization_id:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "SELF_RFQ_NOT_ALLOWED",
                "Cannot send an RFQ to your own organization.",
            )
        sup_org = orgs_by_id.get(target_in.supplier_organization_id)
        if (
            sup_org is None
            or sup_org.verification_status != VerificationStatus.VERIFIED
            or not sup_org.is_discoverable
            or sup_org.org_type not in SUPPLIER_ELIGIBLE_ORG_TYPES
        ):
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_TARGET_SUPPLIER",
                f"Supplier '{target_in.supplier_organization_id}' is not verified and discoverable.",
            )
        if target_in.source_inventory_id is not None:
            inv = inv_by_id.get(target_in.source_inventory_id)
            if (
                inv is None
                or inv.organization_id != sup_org.id
                or inv.verification_status != InventoryVerificationStatus.VERIFIED
            ):
                raise AppException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "INVALID_SOURCE_INVENTORY",
                    f"Inventory '{target_in.source_inventory_id}' does not belong to verified stock of target supplier.",
                )

    initial_status = RFQStatus.SENT if payload.send_immediately else RFQStatus.DRAFT
    rfq = RFQ(
        rfq_number=_generate_rfq_number(),
        buyer_organization_id=caller.organization_id,
        created_by_user_id=caller.user_id,
        part_id=part_obj.id if part_obj else None,
        requested_part_number=resolved_part_number,
        requested_part_name=resolved_part_name,
        requested_manufacturer=resolved_mfg,
        required_quantity=payload.required_quantity,
        unit=payload.unit.strip(),
        required_delivery_date=payload.required_delivery_date,
        delivery_city=payload.delivery_city or buyer_org.city,
        delivery_state=payload.delivery_state or buyer_org.state,
        delivery_country=payload.delivery_country or buyer_org.country,
        technical_notes=payload.technical_notes.strip() if payload.technical_notes else None,
        urgency=payload.urgency,
        status=initial_status,
        expires_at=payload.expires_at,
        sent_at=now if payload.send_immediately else None,
        idempotency_key=payload.idempotency_key,
    )
    db.add(rfq)
    db.flush()

    for target_in in payload.targets:
        db.add(
            RFQTarget(
                rfq_id=rfq.id,
                supplier_organization_id=target_in.supplier_organization_id,
                source_inventory_id=target_in.source_inventory_id,
                target_status=RFQTargetStatus.PENDING,
                invited_at=now if payload.send_immediately else None,
            )
        )

    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=rfq.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="RFQ_CREATED_AND_SENT" if payload.send_immediately else "RFQ_DRAFT_CREATED",
        previous_status=None,
        new_status=initial_status.value,
        summary=(
            f"Created and sent {rfq.rfq_number} to {len(payload.targets)} verified supplier(s)."
            if payload.send_immediately
            else f"Created draft {rfq.rfq_number} targeting {len(payload.targets)} supplier(s)."
        ),
        metadata={"target_count": len(payload.targets), "required_quantity": rfq.required_quantity},
    )
    if payload.send_immediately:
        for target_in in payload.targets:
            create_notification(
                db,
                organization_id=target_in.supplier_organization_id,
                notification_type="RFQ_RECEIVED",
                title=f"New RFQ {rfq.rfq_number}: {rfq.requested_part_name}",
                message=f"{buyer_org.name} requested {rfq.required_quantity} {rfq.unit}.",
                reference_type="RFQ",
                reference_id=rfq.id,
            )

    db.commit()
    db.refresh(rfq)
    reloaded, _ = _load_rfq_for_access(db, rfq.id, caller)
    return _build_rfq_response(
        db, reloaded, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
    )


def send_rfq(db: Session, rfq_id: UUID, caller: CallerContext) -> RFQResponse:
    """Transition a DRAFT RFQ to SENT and record invitation timestamps."""
    rfq, is_buyer = _load_rfq_for_access(db, rfq_id, caller)
    if not is_buyer and caller.role != UserRole.NETWORK_ADMIN:
        raise AppException(status.HTTP_403_FORBIDDEN, "BUYER_REQUIRED", "Only the buyer organization can send this RFQ.")
    if rfq.status != RFQStatus.DRAFT:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_RFQ_TRANSITION",
            f"Cannot send RFQ from status '{rfq.status.value}'; expected 'DRAFT'.",
        )
    if not rfq.targets:
        raise AppException(status.HTTP_422_UNPROCESSABLE_ENTITY, "RFQ_NO_TARGETS", "RFQ must have at least one target supplier.")

    now = datetime.now(timezone.utc)
    if rfq.expires_at is not None:
        exp = rfq.expires_at if rfq.expires_at.tzinfo else rfq.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "RFQ_EXPIRED",
                "Cannot send an RFQ whose expires_at has already passed.",
            )

    prev = rfq.status.value
    rfq.status = RFQStatus.SENT
    rfq.sent_at = now
    for t in rfq.targets:
        t.invited_at = now

    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=rfq.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="RFQ_SENT",
        previous_status=prev,
        new_status=RFQStatus.SENT.value,
        summary=f"Sent {rfq.rfq_number} to {len(rfq.targets)} verified supplier(s).",
    )
    buyer_org = rfq.buyer_organization or db.get(Organization, rfq.buyer_organization_id)
    buyer_label = buyer_org.name if buyer_org else "A buyer organization"
    for t in rfq.targets:
        create_notification(
            db,
            organization_id=t.supplier_organization_id,
            notification_type="RFQ_RECEIVED",
            title=f"New RFQ {rfq.rfq_number}: {rfq.requested_part_name}",
            message=f"{buyer_label} requested {rfq.required_quantity} {rfq.unit}.",
            reference_type="RFQ",
            reference_id=rfq.id,
        )
    db.commit()
    reloaded, _ = _load_rfq_for_access(db, rfq.id, caller)
    return _build_rfq_response(
        db, reloaded, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
    )


def cancel_rfq(
    db: Session,
    rfq_id: UUID,
    caller: CallerContext,
    payload: Optional[RFQActionNoteRequest] = None,
) -> RFQResponse:
    """Cancel an active or draft RFQ from buyer organization."""
    rfq, is_buyer = _load_rfq_for_access(db, rfq_id, caller)
    if not is_buyer and caller.role != UserRole.NETWORK_ADMIN:
        raise AppException(status.HTTP_403_FORBIDDEN, "BUYER_REQUIRED", "Only the buyer organization can cancel this RFQ.")
    if rfq.status not in _ALLOWED_RFQ_CANCEL_STATUSES:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_RFQ_TRANSITION",
            f"Cannot cancel RFQ from status '{rfq.status.value}'.",
        )
    now = datetime.now(timezone.utc)
    prev = rfq.status.value
    rfq.status = RFQStatus.CANCELLED
    rfq.closed_at = now

    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=rfq.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="RFQ_CANCELLED",
        previous_status=prev,
        new_status=RFQStatus.CANCELLED.value,
        summary=f"Cancelled {rfq.rfq_number}." + (f" Reason: {payload.reason}" if payload and payload.reason else ""),
    )
    db.commit()
    reloaded, _ = _load_rfq_for_access(db, rfq.id, caller)
    return _build_rfq_response(
        db, reloaded, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
    )


def close_rfq(
    db: Session,
    rfq_id: UUID,
    caller: CallerContext,
    payload: Optional[RFQActionNoteRequest] = None,
) -> RFQResponse:
    """Close an open RFQ to further supplier quotations."""
    rfq, is_buyer = _load_rfq_for_access(db, rfq_id, caller)
    if not is_buyer and caller.role != UserRole.NETWORK_ADMIN:
        raise AppException(status.HTTP_403_FORBIDDEN, "BUYER_REQUIRED", "Only the buyer organization can close this RFQ.")
    if rfq.status not in _ALLOWED_RFQ_CLOSE_STATUSES:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_RFQ_TRANSITION",
            f"Cannot close RFQ from status '{rfq.status.value}'.",
        )
    now = datetime.now(timezone.utc)
    prev = rfq.status.value
    rfq.status = RFQStatus.CLOSED
    rfq.closed_at = now

    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=rfq.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="RFQ_CLOSED",
        previous_status=prev,
        new_status=RFQStatus.CLOSED.value,
        summary=f"Closed {rfq.rfq_number}." + (f" Note: {payload.reason}" if payload and payload.reason else ""),
    )
    db.commit()
    reloaded, _ = _load_rfq_for_access(db, rfq.id, caller)
    return _build_rfq_response(
        db, reloaded, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
    )


def decline_rfq_as_supplier(
    db: Session,
    rfq_id: UUID,
    caller: CallerContext,
    payload: Optional[RFQActionNoteRequest] = None,
) -> RFQResponse:
    """Allow a targeted supplier to decline quoting an active RFQ."""
    rfq, _ = _load_rfq_for_access(db, rfq_id, caller)
    target = next((t for t in rfq.targets if t.supplier_organization_id == caller.organization_id), None)
    if target is None:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_TARGET_REQUIRED",
            "Only targeted suppliers can decline this RFQ.",
        )
    if rfq.status not in {RFQStatus.SENT, RFQStatus.RESPONSES_RECEIVED}:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "RFQ_NOT_OPEN",
            f"Cannot decline RFQ in status '{rfq.status.value}'.",
        )
    if target.target_status == RFQTargetStatus.QUOTED:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "ALREADY_QUOTED",
            "You have already submitted a quotation; withdraw the quotation instead of declining.",
        )

    now = datetime.now(timezone.utc)
    prev = target.target_status.value
    target.target_status = RFQTargetStatus.DECLINED
    target.responded_at = now
    if payload and payload.reason:
        target.supplier_notes = payload.reason.strip()

    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=rfq.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="RFQ_SUPPLIER_DECLINED",
        previous_status=prev,
        new_status=RFQTargetStatus.DECLINED.value,
        summary="Targeted supplier declined RFQ.",
        metadata={"supplier_organization_id": str(caller.organization_id)},
    )
    db.commit()
    reloaded, _ = _load_rfq_for_access(db, rfq.id, caller)
    return _build_rfq_response(
        db, reloaded, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
    )


def get_rfq_detail(db: Session, rfq_id: UUID, caller: CallerContext) -> RFQResponse:
    """Get RFQ detail with strict buyer/targeted-supplier isolation."""
    rfq, _ = _load_rfq_for_access(db, rfq_id, caller)
    return _build_rfq_response(
        db, rfq, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
    )


def list_rfqs(
    db: Session,
    caller: CallerContext,
    *,
    role_view: str = "all",
    status_filter: Optional[RFQStatus] = None,
    page: int = 1,
    page_size: int = 20,
) -> RFQListResponse:
    """List RFQs visible to the caller's organization (sent by buyer or received by supplier)."""
    if role_view not in {"all", "buyer", "supplier"}:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_ROLE_VIEW",
            "role_view must be 'all', 'buyer', or 'supplier'.",
        )

    stmt = select(RFQ).options(selectinload(RFQ.targets), selectinload(RFQ.buyer_organization))

    if caller.role != UserRole.NETWORK_ADMIN:
        buyer_cond = RFQ.buyer_organization_id == caller.organization_id
        supplier_cond = RFQ.id.in_(
            select(RFQTarget.rfq_id).where(RFQTarget.supplier_organization_id == caller.organization_id)
        ) & (RFQ.status != RFQStatus.DRAFT)

        if role_view == "buyer":
            stmt = stmt.where(buyer_cond)
        elif role_view == "supplier":
            stmt = stmt.where(supplier_cond)
        else:
            stmt = stmt.where(or_(buyer_cond, supplier_cond))

    if status_filter is not None:
        stmt = stmt.where(RFQ.status == status_filter)

    stmt = stmt.order_by(RFQ.created_at.desc(), RFQ.id.desc())
    all_rfqs = list(db.execute(stmt).scalars().all())
    total_items = len(all_rfqs)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_rfqs = all_rfqs[start : start + page_size]

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    items = [
        _build_rfq_response(db, r, viewer_org_id=caller.organization_id, is_admin=is_admin)
        for r in page_rfqs
    ]
    return RFQListResponse(
        items=items,
        total=total_items,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
