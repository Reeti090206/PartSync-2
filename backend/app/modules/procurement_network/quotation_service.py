"""Supplier quotation creation, versioned revisions, expiry, withdrawal, and isolation (Checkpoint 6.7)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import (
    InventoryVerificationStatus,
    QuotationStatus,
    RFQStatus,
    RFQTargetStatus,
    UserRole,
)
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.compatibility.service import compare_parts
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.notifications.service import create_notification
from app.modules.procurement_network.events import record_procurement_event
from app.modules.procurement_network.models import Quotation, QuotationVersion, RFQ, RFQTarget
from app.modules.procurement_network.schemas import (
    QuotationListResponse,
    QuotationResponse,
    QuotationSubmitRequest,
    QuotationVersionResponse,
)


def _generate_quotation_number() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"QTN-{stamp}-{uuid4().hex[:6].upper()}"


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _is_quotation_expired(q: Quotation, now: Optional[datetime] = None) -> bool:
    ref = now or datetime.now(timezone.utc)
    if q.status == QuotationStatus.EXPIRED:
        return True
    return _ensure_utc(q.valid_until) <= ref


def _resolve_compatibility_classification(
    db: Session,
    rfq: RFQ,
    offered_part_id: Optional[UUID],
    requested_classification: Optional[str],
) -> str:
    valid_labels = {c.value for c in CompatibilityClassification}
    if offered_part_id is not None and rfq.part_id is not None:
        if offered_part_id == rfq.part_id:
            return CompatibilityClassification.EXACT.value
        rfq_part = db.get(Part, rfq.part_id)
        offered_part = db.get(Part, offered_part_id)
        if rfq_part is not None and offered_part is not None:
            result = compare_parts(rfq_part, offered_part)
            return result.classification.value

    if requested_classification is not None:
        norm = requested_classification.strip().upper()
        if norm not in valid_labels:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_COMPATIBILITY_CLASSIFICATION",
                f"compatibility_classification must be one of {sorted(valid_labels)}.",
            )
        return norm
    return CompatibilityClassification.EXACT.value if offered_part_id == rfq.part_id else CompatibilityClassification.POTENTIAL_ALTERNATIVE.value


def build_quotation_response(db: Session, q: Quotation, now: Optional[datetime] = None) -> QuotationResponse:
    rfq = q.rfq or db.get(RFQ, q.rfq_id)
    sup_org = q.supplier_organization or db.get(Organization, q.supplier_organization_id)
    ref = now or datetime.now(timezone.utc)
    expired = _is_quotation_expired(q, ref)
    effective_status = (
        QuotationStatus.EXPIRED
        if q.status == QuotationStatus.PENDING and expired
        else q.status
    )
    total_price = (q.unit_price * Decimal(q.offered_quantity)).quantize(Decimal("0.01"))
    return QuotationResponse(
        id=q.id,
        quotation_number=q.quotation_number,
        rfq_id=q.rfq_id,
        rfq_number=rfq.rfq_number if rfq else "",
        rfq_target_id=q.rfq_target_id,
        buyer_organization_id=rfq.buyer_organization_id if rfq else UUID(int=0),
        supplier_organization_id=q.supplier_organization_id,
        supplier_name=sup_org.name if sup_org else "Verified Supplier",
        supplier_city=sup_org.city if sup_org else None,
        submitted_by_user_id=q.submitted_by_user_id,
        part_id=q.part_id,
        source_inventory_id=q.source_inventory_id,
        compatibility_classification=q.compatibility_classification,
        unit_price=q.unit_price,
        currency=q.currency,
        offered_quantity=q.offered_quantity,
        total_price=total_price,
        lead_time_days=q.lead_time_days,
        condition=q.condition,
        warranty_terms=q.warranty_terms,
        notes=q.notes,
        valid_until=q.valid_until,
        is_expired=expired,
        status=effective_status,
        current_version=q.current_version,
        created_at=q.created_at,
        updated_at=q.updated_at,
        versions=[QuotationVersionResponse.model_validate(v) for v in q.versions],
    )


def submit_or_revise_rfq_quotation(
    db: Session,
    rfq_id: UUID,
    payload: QuotationSubmitRequest,
    caller: CallerContext,
) -> QuotationResponse:
    """Submit initial supplier quotation or create an immutable revision if PENDING."""
    now = datetime.now(timezone.utc)
    rfq = db.execute(
        select(RFQ).options(selectinload(RFQ.targets)).where(RFQ.id == rfq_id)
    ).scalar_one_or_none()
    if rfq is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "RFQ_NOT_FOUND", "RFQ not found.")

    if rfq.buyer_organization_id == caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "BUYER_CANNOT_QUOTE_OWN_RFQ",
            "Buyer organization cannot submit a supplier quotation for its own RFQ.",
        )

    target = next((t for t in rfq.targets if t.supplier_organization_id == caller.organization_id), None)
    if target is None:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_NOT_TARGETED",
            "Only suppliers targeted by this RFQ can submit quotations.",
        )

    if rfq.status not in {RFQStatus.SENT, RFQStatus.RESPONSES_RECEIVED}:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "RFQ_NOT_OPEN_FOR_QUOTES",
            f"Cannot submit quotation when RFQ status is '{rfq.status.value}'.",
        )

    if rfq.expires_at is not None and _ensure_utc(rfq.expires_at) <= now:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "RFQ_EXPIRED",
            "This RFQ has expired and is no longer accepting quotations.",
        )

    if _ensure_utc(payload.valid_until) <= now:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_VALID_UNTIL",
            "Quotation valid_until must be in the future.",
        )

    offered_part_id = payload.part_id if payload.part_id is not None else rfq.part_id
    if offered_part_id is not None and db.get(Part, offered_part_id) is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "PART_NOT_FOUND", "Referenced part_id does not exist.")

    src_inv_id = payload.source_inventory_id if payload.source_inventory_id is not None else target.source_inventory_id
    if src_inv_id is not None:
        inv = db.get(Inventory, src_inv_id)
        if (
            inv is None
            or inv.organization_id != caller.organization_id
            or inv.verification_status != InventoryVerificationStatus.VERIFIED
        ):
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_SOURCE_INVENTORY",
                "source_inventory_id must belong to verified inventory of your supplier organization.",
            )

    compat_label = _resolve_compatibility_classification(
        db,
        rfq,
        offered_part_id,
        payload.compatibility_classification,
    )

    existing = db.execute(
        select(Quotation)
        .options(selectinload(Quotation.versions), selectinload(Quotation.rfq), selectinload(Quotation.supplier_organization))
        .where(
            Quotation.rfq_id == rfq.id,
            Quotation.supplier_organization_id == caller.organization_id,
        )
    ).scalar_one_or_none()

    if existing is None:
        quotation = Quotation(
            quotation_number=_generate_quotation_number(),
            rfq_id=rfq.id,
            rfq_target_id=target.id,
            supplier_organization_id=caller.organization_id,
            submitted_by_user_id=caller.user_id,
            part_id=offered_part_id,
            source_inventory_id=src_inv_id,
            compatibility_classification=compat_label,
            unit_price=payload.unit_price,
            currency=payload.currency,
            offered_quantity=payload.offered_quantity,
            lead_time_days=payload.lead_time_days,
            condition=payload.condition,
            warranty_terms=payload.warranty_terms.strip() if payload.warranty_terms else None,
            notes=payload.notes.strip() if payload.notes else None,
            valid_until=payload.valid_until,
            status=QuotationStatus.PENDING,
            current_version=1,
        )
        db.add(quotation)
        db.flush()

        db.add(
            QuotationVersion(
                quotation_id=quotation.id,
                version_number=1,
                submitted_by_user_id=caller.user_id,
                compatibility_classification=compat_label,
                unit_price=payload.unit_price,
                currency=payload.currency,
                offered_quantity=payload.offered_quantity,
                lead_time_days=payload.lead_time_days,
                condition=payload.condition,
                warranty_terms=quotation.warranty_terms,
                notes=quotation.notes,
                valid_until=payload.valid_until,
            )
        )

        target.target_status = RFQTargetStatus.QUOTED
        target.responded_at = now
        if rfq.status == RFQStatus.SENT:
            rfq.status = RFQStatus.RESPONSES_RECEIVED

        record_procurement_event(
            db,
            entity_type="RFQ",
            entity_id=rfq.id,
            organization_id=caller.organization_id,
            actor_user_id=caller.user_id,
            event_type="QUOTATION_SUBMITTED",
            previous_status=RFQTargetStatus.PENDING.value,
            new_status=RFQTargetStatus.QUOTED.value,
            summary=f"Supplier submitted quotation {quotation.quotation_number} ({payload.currency} {payload.unit_price} x {payload.offered_quantity}).",
            metadata={"quotation_id": str(quotation.id), "version": 1},
        )
        sup_org = db.get(Organization, caller.organization_id)
        create_notification(
            db,
            organization_id=rfq.buyer_organization_id,
            notification_type="QUOTATION_RECEIVED",
            title=f"Quotation {quotation.quotation_number} received",
            message=f"{sup_org.name if sup_org else 'Supplier'} quoted {payload.currency} {payload.unit_price} x {payload.offered_quantity} on {rfq.rfq_number}.",
            reference_type="RFQ",
            reference_id=rfq.id,
        )
        db.commit()
    else:
        if existing.status != QuotationStatus.PENDING or _is_quotation_expired(existing, now):
            raise AppException(
                status.HTTP_409_CONFLICT,
                "QUOTATION_NOT_REVISABLE",
                f"Cannot revise quotation in status '{existing.status.value}' or after expiry.",
            )
        next_version = existing.current_version + 1
        existing.submitted_by_user_id = caller.user_id
        existing.part_id = offered_part_id
        existing.source_inventory_id = src_inv_id
        existing.compatibility_classification = compat_label
        existing.unit_price = payload.unit_price
        existing.currency = payload.currency
        existing.offered_quantity = payload.offered_quantity
        existing.lead_time_days = payload.lead_time_days
        existing.condition = payload.condition
        existing.warranty_terms = payload.warranty_terms.strip() if payload.warranty_terms else None
        existing.notes = payload.notes.strip() if payload.notes else None
        existing.valid_until = payload.valid_until
        existing.current_version = next_version

        db.add(
            QuotationVersion(
                quotation_id=existing.id,
                version_number=next_version,
                submitted_by_user_id=caller.user_id,
                compatibility_classification=compat_label,
                unit_price=payload.unit_price,
                currency=payload.currency,
                offered_quantity=payload.offered_quantity,
                lead_time_days=payload.lead_time_days,
                condition=payload.condition,
                warranty_terms=existing.warranty_terms,
                notes=existing.notes,
                valid_until=payload.valid_until,
            )
        )
        target.target_status = RFQTargetStatus.QUOTED
        target.responded_at = now
        if rfq.status == RFQStatus.SENT:
            rfq.status = RFQStatus.RESPONSES_RECEIVED

        record_procurement_event(
            db,
            entity_type="RFQ",
            entity_id=rfq.id,
            organization_id=caller.organization_id,
            actor_user_id=caller.user_id,
            event_type="QUOTATION_REVISED",
            previous_status=f"v{next_version - 1}",
            new_status=f"v{next_version}",
            summary=f"Supplier revised quotation {existing.quotation_number} to v{next_version}.",
            metadata={"quotation_id": str(existing.id), "version": next_version},
        )
        sup_org = db.get(Organization, caller.organization_id)
        create_notification(
            db,
            organization_id=rfq.buyer_organization_id,
            notification_type="QUOTATION_REVISED",
            title=f"Quotation {existing.quotation_number} revised (v{next_version})",
            message=f"{sup_org.name if sup_org else 'Supplier'} updated quote on {rfq.rfq_number} to {payload.currency} {payload.unit_price}.",
            reference_type="RFQ",
            reference_id=rfq.id,
        )
        db.commit()
        quotation = existing

    reloaded = _load_quotation_with_access(db, quotation.id, caller)
    return build_quotation_response(db, reloaded, now=now)


def revise_quotation_by_id(
    db: Session,
    quotation_id: UUID,
    payload: QuotationSubmitRequest,
    caller: CallerContext,
) -> QuotationResponse:
    """Revise an existing quotation directly by quotation_id."""
    q = _load_quotation_with_access(db, quotation_id, caller)
    if q.supplier_organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_OWNER_REQUIRED",
            "Only the submitting supplier organization can revise this quotation.",
        )
    return submit_or_revise_rfq_quotation(db, q.rfq_id, payload, caller)


def withdraw_quotation(db: Session, quotation_id: UUID, caller: CallerContext) -> QuotationResponse:
    """Allow the submitting supplier to withdraw a PENDING quotation."""
    q = _load_quotation_with_access(db, quotation_id, caller)
    if q.supplier_organization_id != caller.organization_id and caller.role != UserRole.NETWORK_ADMIN:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_OWNER_REQUIRED",
            "Only the submitting supplier organization can withdraw this quotation.",
        )
    if q.status != QuotationStatus.PENDING:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_QUOTATION_TRANSITION",
            f"Cannot withdraw quotation from status '{q.status.value}'.",
        )
    prev = q.status.value
    q.status = QuotationStatus.WITHDRAWN
    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=q.rfq_id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="QUOTATION_WITHDRAWN",
        previous_status=prev,
        new_status=QuotationStatus.WITHDRAWN.value,
        summary=f"Supplier withdrew quotation {q.quotation_number}.",
        metadata={"quotation_id": str(q.id)},
    )
    db.commit()
    reloaded = _load_quotation_with_access(db, q.id, caller)
    return build_quotation_response(db, reloaded)


def _load_quotation_with_access(db: Session, quotation_id: UUID, caller: CallerContext) -> Quotation:
    stmt = (
        select(Quotation)
        .options(
            selectinload(Quotation.versions),
            selectinload(Quotation.rfq),
            selectinload(Quotation.supplier_organization),
        )
        .where(Quotation.id == quotation_id)
    )
    q = db.execute(stmt).scalar_one_or_none()
    if q is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "QUOTATION_NOT_FOUND", "Quotation not found.")

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_supplier = q.supplier_organization_id == caller.organization_id
    is_buyer = q.rfq is not None and q.rfq.buyer_organization_id == caller.organization_id
    if not (is_admin or is_supplier or is_buyer):
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "QUOTATION_ACCESS_DENIED",
            "You do not have permission to view this quotation.",
        )
    return q


def get_quotation_detail(db: Session, quotation_id: UUID, caller: CallerContext) -> QuotationResponse:
    q = _load_quotation_with_access(db, quotation_id, caller)
    return build_quotation_response(db, q)


def list_rfq_quotations(db: Session, rfq_id: UUID, caller: CallerContext) -> List[QuotationResponse]:
    """List quotations on an RFQ. Buyers see all; targeted suppliers see ONLY their own."""
    rfq = db.execute(select(RFQ).options(selectinload(RFQ.targets)).where(RFQ.id == rfq_id)).scalar_one_or_none()
    if rfq is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "RFQ_NOT_FOUND", "RFQ not found.")

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_buyer = rfq.buyer_organization_id == caller.organization_id
    is_targeted = any(t.supplier_organization_id == caller.organization_id for t in rfq.targets)

    if not (is_admin or is_buyer or is_targeted):
        raise AppException(status.HTTP_403_FORBIDDEN, "RFQ_ACCESS_DENIED", "Access denied for this RFQ.")

    stmt = (
        select(Quotation)
        .options(
            selectinload(Quotation.versions),
            selectinload(Quotation.rfq),
            selectinload(Quotation.supplier_organization),
        )
        .where(Quotation.rfq_id == rfq_id)
        .order_by(Quotation.updated_at.desc())
    )
    if not (is_admin or is_buyer):
        stmt = stmt.where(Quotation.supplier_organization_id == caller.organization_id)

    quotes = db.execute(stmt).scalars().all()
    now = datetime.now(timezone.utc)
    return [build_quotation_response(db, q, now=now) for q in quotes]


def list_my_quotations(
    db: Session,
    caller: CallerContext,
    *,
    role_view: str = "all",
    status_filter: Optional[QuotationStatus] = None,
    page: int = 1,
    page_size: int = 20,
) -> QuotationListResponse:
    """List quotations relevant to caller's organization (buyer received or supplier submitted)."""
    stmt = (
        select(Quotation)
        .join(RFQ, RFQ.id == Quotation.rfq_id)
        .options(
            selectinload(Quotation.versions),
            selectinload(Quotation.rfq),
            selectinload(Quotation.supplier_organization),
        )
    )
    if caller.role != UserRole.NETWORK_ADMIN:
        if role_view == "supplier":
            stmt = stmt.where(Quotation.supplier_organization_id == caller.organization_id)
        elif role_view == "buyer":
            stmt = stmt.where(RFQ.buyer_organization_id == caller.organization_id)
        else:
            stmt = stmt.where(
                or_(
                    Quotation.supplier_organization_id == caller.organization_id,
                    RFQ.buyer_organization_id == caller.organization_id,
                )
            )

    if status_filter is not None:
        stmt = stmt.where(Quotation.status == status_filter)

    stmt = stmt.order_by(Quotation.updated_at.desc(), Quotation.id.desc())
    all_items = list(db.execute(stmt).scalars().all())
    total_items = len(all_items)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    start = (page - 1) * page_size
    now = datetime.now(timezone.utc)
    return QuotationListResponse(
        items=[build_quotation_response(db, q, now=now) for q in all_items[start : start + page_size]],
        total=total_items,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
