"""Buyer quotation comparison and single-winner selection workflows (Checkpoint 6.8)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import QuotationStatus, RFQStatus, UserRole
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.notifications.service import create_notification
from app.modules.procurement_network.events import record_procurement_event
from app.modules.procurement_network.models import Quotation, RFQ
from app.modules.procurement_network.quotation_service import (
    _is_quotation_expired,
    build_quotation_response,
)
from app.modules.procurement_network.rfq_service import _build_rfq_response
from app.modules.procurement_network.schemas import (
    QuotationResponse,
    QuoteComparisonItem,
    QuoteComparisonResponse,
    SelectQuotationRequest,
    SelectQuotationResponse,
)
from app.modules.suppliers.geo import (
    has_usable_coordinates,
    haversine_km,
    mask_distance_for_privacy,
)


def compare_rfq_quotations(
    db: Session,
    rfq_id: UUID,
    caller: CallerContext,
) -> QuoteComparisonResponse:
    """Compare quotations for a buyer RFQ without mixing currencies or hiding incompatibilities."""
    rfq = db.execute(
        select(RFQ)
        .options(selectinload(RFQ.buyer_organization), selectinload(RFQ.targets))
        .where(RFQ.id == rfq_id)
    ).scalar_one_or_none()
    if rfq is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "RFQ_NOT_FOUND", "RFQ not found.")

    if caller.role != UserRole.NETWORK_ADMIN and rfq.buyer_organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "BUYER_ONLY_COMPARISON",
            "Only the buyer organization can compare quotations across suppliers.",
        )

    quotes = list(
        db.execute(
            select(Quotation)
            .options(
                selectinload(Quotation.versions),
                selectinload(Quotation.rfq),
                selectinload(Quotation.supplier_organization),
            )
            .where(Quotation.rfq_id == rfq_id)
            .order_by(Quotation.created_at.asc())
        )
        .scalars()
        .all()
    )

    now = datetime.now(timezone.utc)
    buyer_org = rfq.buyer_organization or db.get(Organization, rfq.buyer_organization_id)
    buyer_has_coords = buyer_org is not None and has_usable_coordinates(buyer_org.latitude, buyer_org.longitude)

    currencies_present = sorted({q.currency for q in quotes})
    currency_mismatch = len(currencies_present) > 1
    currency_note = (
        "Multiple currencies detected ("
        + ", ".join(currencies_present)
        + "). Exchange rates are never fabricated; prices are evaluated strictly within each currency."
        if currency_mismatch
        else None
    )

    eligible_for_ranking: List[QuoteComparisonItem] = []
    comparison_items: List[QuoteComparisonItem] = []

    for q in quotes:
        q_resp = build_quotation_response(db, q, now=now)
        expired = q_resp.is_expired or q_resp.status == QuotationStatus.EXPIRED
        is_incompat = q.compatibility_classification == CompatibilityClassification.INCOMPATIBLE.value
        is_exact = q.compatibility_classification == CompatibilityClassification.EXACT.value
        requires_val = q.compatibility_classification in {
            CompatibilityClassification.POTENTIAL_ALTERNATIVE.value,
            CompatibilityClassification.RELATED.value,
        }
        meets_qty = q.offered_quantity >= rfq.required_quantity

        dist_km: Optional[float] = None
        sup_org = q.supplier_organization
        if (
            buyer_has_coords
            and buyer_org is not None
            and sup_org is not None
            and has_usable_coordinates(sup_org.latitude, sup_org.longitude)
        ):
            raw_dist = haversine_km(buyer_org.latitude, buyer_org.longitude, sup_org.latitude, sup_org.longitude)
            dist_km = mask_distance_for_privacy(raw_dist, bool(sup_org.hide_exact_coordinates))

        warnings: List[str] = []
        highlights: List[str] = []
        ineligible_reason: Optional[str] = None
        eligible = True

        if expired:
            eligible = False
            ineligible_reason = "Quotation has expired."
            warnings.append("Expired quotation — supplier must revise validity before selection.")
        elif q.status in {QuotationStatus.WITHDRAWN, QuotationStatus.REJECTED}:
            eligible = False
            ineligible_reason = f"Quotation is {q.status.value}."
            warnings.append(f"Quotation status is {q.status.value}.")

        if is_incompat:
            eligible = False
            ineligible_reason = "Incompatible technical specification conflict."
            warnings.append("INCOMPATIBLE: Confirmed technical conflict with requested part.")
        elif requires_val:
            warnings.append(
                f"Compatibility is {q.compatibility_classification}; engineering validation required before purchase."
            )
        else:
            highlights.append("Exact canonical part match.")

        if not meets_qty:
            warnings.append(
                f"Shortfall: offered {q.offered_quantity} {rfq.unit} vs requested {rfq.required_quantity} {rfq.unit}."
            )
        else:
            highlights.append(f"Meets required quantity ({q.offered_quantity} {rfq.unit}).")

        item = QuoteComparisonItem(
            quotation=q_resp,
            meets_required_quantity=meets_qty,
            distance_km=dist_km,
            is_compatible_exact=is_exact,
            is_incompatible=is_incompat,
            requires_engineering_validation=requires_val,
            is_eligible_for_selection=eligible,
            ineligible_reason=ineligible_reason,
            warnings=warnings,
            highlights=highlights,
        )
        comparison_items.append(item)
        if eligible:
            eligible_for_ranking.append(item)

    # Lowest unit & total price per currency (strictly same-currency comparisons)
    lowest_unit_by_cur: Dict[str, UUID] = {}
    lowest_total_by_cur: Dict[str, UUID] = {}
    for cur in currencies_present:
        cur_items = [c for c in eligible_for_ranking if c.quotation.currency == cur]
        if cur_items:
            best_u = min(
                cur_items,
                key=lambda c: (c.quotation.unit_price, c.quotation.lead_time_days, str(c.quotation.id)),
            )
            best_t = min(
                cur_items,
                key=lambda c: (c.quotation.total_price, c.quotation.lead_time_days, str(c.quotation.id)),
            )
            lowest_unit_by_cur[cur] = best_u.quotation.id
            lowest_total_by_cur[cur] = best_t.quotation.id

    fastest_id: Optional[UUID] = None
    recommended_id: Optional[UUID] = None
    if eligible_for_ranking:
        fastest = min(
            eligible_for_ranking,
            key=lambda c: (c.quotation.lead_time_days, c.quotation.unit_price, str(c.quotation.id)),
        )
        fastest_id = fastest.quotation.id

        # Pick explainable recommendation among eligible non-incompatible offers:
        # Priority: Exact compatibility > meets quantity > faster lead time > lower price (when single currency)
        def _rec_key(c: QuoteComparisonItem) -> tuple:
            exact_flag = 0 if c.is_compatible_exact else 1
            qty_flag = 0 if c.meets_required_quantity else 1
            dist = c.distance_km if c.distance_km is not None else float("inf")
            price_val = c.quotation.unit_price if not currency_mismatch else Decimal("0")
            return (exact_flag, qty_flag, c.quotation.lead_time_days, price_val, dist, str(c.quotation.id))

        recommended = min(eligible_for_ranking, key=_rec_key)
        recommended_id = recommended.quotation.id
        summary = (
            f"Recommended {recommended.quotation.quotation_number} from {recommended.quotation.supplier_name} "
            f"({'exact match' if recommended.is_compatible_exact else recommended.quotation.compatibility_classification}, "
            f"{recommended.quotation.currency} {recommended.quotation.unit_price}/{rfq.unit}, "
            f"lead time {recommended.quotation.lead_time_days}d)."
        )
    elif quotes:
        summary = "No eligible quotations available for automatic recommendation (all quotes expired, withdrawn, rejected, or incompatible)."
    else:
        summary = "No quotations received yet for this RFQ."

    # Sort comparison items putting recommended/eligible exact quotes first, incompatible/expired last
    comparison_items.sort(
        key=lambda c: (
            0 if c.is_eligible_for_selection else 1,
            1 if c.is_incompatible else 0,
            0 if c.is_compatible_exact else 1,
            0 if c.meets_required_quantity else 1,
            c.quotation.lead_time_days,
            c.quotation.unit_price if not currency_mismatch else Decimal("0"),
            str(c.quotation.id),
        )
    )

    return QuoteComparisonResponse(
        rfq_id=rfq.id,
        rfq_number=rfq.rfq_number,
        required_quantity=rfq.required_quantity,
        unit=rfq.unit,
        currencies_present=currencies_present,
        currency_mismatch=currency_mismatch,
        currency_note=currency_note,
        lowest_unit_price_by_currency=lowest_unit_by_cur,
        lowest_total_price_by_currency=lowest_total_by_cur,
        fastest_lead_time_quotation_id=fastest_id,
        recommended_quotation_id=recommended_id,
        recommendation_summary=summary,
        items=comparison_items,
    )


def select_winning_quotation(
    db: Session,
    rfq_id: UUID,
    payload: SelectQuotationRequest,
    caller: CallerContext,
) -> SelectQuotationResponse:
    """Select one winning quotation for an RFQ, rejecting expired, incompatible, or conflicting selections."""
    now = datetime.now(timezone.utc)
    rfq = db.execute(
        select(RFQ)
        .options(selectinload(RFQ.targets), selectinload(RFQ.buyer_organization))
        .where(RFQ.id == rfq_id)
    ).scalar_one_or_none()
    if rfq is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "RFQ_NOT_FOUND", "RFQ not found.")

    if caller.role != UserRole.NETWORK_ADMIN and rfq.buyer_organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "BUYER_REQUIRED",
            "Only the buyer organization can select a winning quotation.",
        )

    if rfq.selected_quotation_id is not None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "SELECTION_CONFLICT",
            f"A quotation ({rfq.selected_quotation_id}) has already been selected for this RFQ.",
        )

    if rfq.status not in {RFQStatus.SENT, RFQStatus.RESPONSES_RECEIVED}:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "RFQ_NOT_SELECTABLE",
            f"Cannot select a quotation when RFQ status is '{rfq.status.value}'.",
        )

    quotes = list(
        db.execute(
            select(Quotation)
            .options(
                selectinload(Quotation.versions),
                selectinload(Quotation.rfq),
                selectinload(Quotation.supplier_organization),
            )
            .where(Quotation.rfq_id == rfq.id)
        )
        .scalars()
        .all()
    )

    selected = next((q for q in quotes if q.id == payload.quotation_id), None)
    if selected is None:
        raise AppException(
            status.HTTP_404_NOT_FOUND,
            "QUOTATION_NOT_FOUND",
            "Quotation does not exist on this RFQ.",
        )

    if selected.status != QuotationStatus.PENDING:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "QUOTATION_NOT_PENDING",
            f"Cannot select quotation in status '{selected.status.value}'.",
        )

    if _is_quotation_expired(selected, now):
        selected.status = QuotationStatus.EXPIRED
        db.commit()
        raise AppException(
            status.HTTP_409_CONFLICT,
            "QUOTATION_EXPIRED",
            "Selected quotation has expired and cannot be accepted.",
        )

    if selected.compatibility_classification == CompatibilityClassification.INCOMPATIBLE.value:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INCOMPATIBLE_QUOTATION_BLOCKED",
            "Cannot accept an INCOMPATIBLE quotation.",
        )

    if (
        selected.compatibility_classification
        in {
            CompatibilityClassification.POTENTIAL_ALTERNATIVE.value,
            CompatibilityClassification.RELATED.value,
        }
        and not payload.engineering_validation_confirmed
    ):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "ENGINEERING_VALIDATION_REQUIRED",
            "Selecting a non-exact alternative requires engineering_validation_confirmed=True.",
        )

    selected.status = QuotationStatus.ACCEPTED
    rejected_ids: List[UUID] = []
    for other in quotes:
        if other.id == selected.id:
            continue
        if other.status == QuotationStatus.PENDING:
            if _is_quotation_expired(other, now):
                other.status = QuotationStatus.EXPIRED
            else:
                other.status = QuotationStatus.REJECTED
                rejected_ids.append(other.id)

    prev_rfq_status = rfq.status.value
    rfq.selected_quotation_id = selected.id
    rfq.status = RFQStatus.CLOSED
    rfq.closed_at = now

    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=rfq.id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="QUOTATION_SELECTED",
        previous_status=prev_rfq_status,
        new_status=RFQStatus.CLOSED.value,
        summary=(
            f"Buyer selected winning quotation {selected.quotation_number}."
            + (f" Note: {payload.selection_note}" if payload.selection_note else "")
        ),
        metadata={
            "selected_quotation_id": str(selected.id),
            "rejected_quotation_ids": [str(rid) for rid in rejected_ids],
        },
    )
    create_notification(
        db,
        organization_id=selected.supplier_organization_id,
        notification_type="QUOTATION_ACCEPTED",
        title=f"Quotation {selected.quotation_number} accepted",
        message=f"Buyer accepted your quotation for {rfq.rfq_number}.",
        reference_type="RFQ",
        reference_id=rfq.id,
    )
    for other in quotes:
        if other.id in rejected_ids:
            create_notification(
                db,
                organization_id=other.supplier_organization_id,
                notification_type="QUOTATION_REJECTED",
                title=f"Quotation {other.quotation_number} not selected",
                message=f"Buyer selected another quotation for {rfq.rfq_number}.",
                reference_type="RFQ",
                reference_id=rfq.id,
            )
    db.commit()

    reloaded_rfq = db.execute(
        select(RFQ)
        .options(selectinload(RFQ.targets), selectinload(RFQ.buyer_organization))
        .where(RFQ.id == rfq.id)
    ).scalar_one()
    reloaded_quote = db.execute(
        select(Quotation)
        .options(
            selectinload(Quotation.versions),
            selectinload(Quotation.rfq),
            selectinload(Quotation.supplier_organization),
        )
        .where(Quotation.id == selected.id)
    ).scalar_one()

    return SelectQuotationResponse(
        rfq=_build_rfq_response(
            db, reloaded_rfq, viewer_org_id=caller.organization_id, is_admin=caller.role == UserRole.NETWORK_ADMIN
        ),
        selected_quotation=build_quotation_response(db, reloaded_quote, now=now),
        rejected_quotation_ids=rejected_ids,
    )


def reject_quotation_as_buyer(
    db: Session,
    quotation_id: UUID,
    caller: CallerContext,
    reason: Optional[str] = None,
) -> QuotationResponse:
    """Allow buyer organization to explicitly reject an individual PENDING quotation."""
    q = db.execute(
        select(Quotation)
        .options(
            selectinload(Quotation.versions),
            selectinload(Quotation.rfq),
            selectinload(Quotation.supplier_organization),
        )
        .where(Quotation.id == quotation_id)
    ).scalar_one_or_none()
    if q is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "QUOTATION_NOT_FOUND", "Quotation not found.")

    if caller.role != UserRole.NETWORK_ADMIN and (q.rfq is None or q.rfq.buyer_organization_id != caller.organization_id):
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "BUYER_REQUIRED",
            "Only the RFQ buyer organization can reject this quotation.",
        )

    if q.status != QuotationStatus.PENDING:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_QUOTATION_TRANSITION",
            f"Cannot reject quotation in status '{q.status.value}'.",
        )

    prev = q.status.value
    q.status = QuotationStatus.REJECTED
    record_procurement_event(
        db,
        entity_type="RFQ",
        entity_id=q.rfq_id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="QUOTATION_REJECTED",
        previous_status=prev,
        new_status=QuotationStatus.REJECTED.value,
        summary=f"Buyer rejected quotation {q.quotation_number}." + (f" Reason: {reason}" if reason else ""),
        metadata={"quotation_id": str(q.id)},
    )
    db.commit()
    db.refresh(q)
    return build_quotation_response(db, q)
