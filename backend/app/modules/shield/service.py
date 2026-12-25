"""PartSync Shield privacy-preserving discovery, introduction, and mutual consent service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import AppException, not_found
from app.core.rbac import ensure_org_access
from app.db.enums import (
    InventoryVerificationStatus,
    ShieldAvailabilityBand,
    ShieldConsentStatus,
    ShieldIntroductionStatus,
    ShieldMatchType,
    ShieldRequestStatus,
    VerificationStatus,
)
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part, PartAlias
from app.modules.normalization.rules import normalize_part_number
from app.modules.organizations.models import Organization
from app.modules.shield.models import ShieldMatch, ShieldRequest
from app.modules.shield.schemas import (
    ShieldBuyerMatchResponse,
    ShieldRequestCreate,
    ShieldRequestResponse,
    ShieldRevealedContact,
    ShieldSupplierRequestResponse,
)


def is_mutually_approved(match: ShieldMatch) -> bool:
    """Return True ONLY when both buyer and supplier have explicitly approved identity disclosure."""
    return (
        match.buyer_consent == ShieldConsentStatus.APPROVED
        and match.supplier_consent == ShieldConsentStatus.APPROVED
    )


def format_coarse_region(org: Organization) -> str:
    """Return coarse city/state label only — never street address or coordinates."""
    city = (org.city or "").strip()
    state = (org.state or "").strip()
    if city and state:
        return f"{city}, {state}"
    return city or state or "Verified Region"


def _build_revealed_contact(org: Organization) -> ShieldRevealedContact:
    return ShieldRevealedContact(
        organization_id=org.id,
        organization_name=org.name,
        org_type=org.org_type,
        city=org.city,
        state=org.state,
        address=org.address,
        contact_email=org.contact_email,
        contact_phone=org.contact_phone,
    )


def build_buyer_match_response(match: ShieldMatch) -> ShieldBuyerMatchResponse:
    """Serialize a ShieldMatch for the buyer without leaking supplier identity, stock, or location."""
    mutual = is_mutually_approved(match)
    revealed: Optional[ShieldRevealedContact] = (
        _build_revealed_contact(match.supplier_org) if mutual else None
    )
    return ShieldBuyerMatchResponse(
        id=match.id,
        anonymous_label=match.anonymous_label,
        match_type=match.match_type,
        part_id=match.part_id,
        canonical_part_number=match.part.canonical_part_number,
        part_name=match.part.name,
        category=match.part.category,
        manufacturer=match.part.manufacturer,
        condition=match.condition,
        availability_band=match.availability_band,
        region_label=match.region_label,
        introduction_status=match.introduction_status,
        buyer_consent=match.buyer_consent,
        supplier_consent=match.supplier_consent,
        mutual_approval=mutual,
        revealed_at=match.revealed_at if mutual else None,
        revealed_contact=revealed,
    )


def build_buyer_request_response(req: ShieldRequest) -> ShieldRequestResponse:
    """Serialize a ShieldRequest for its owning buyer organization."""
    return ShieldRequestResponse(
        id=req.id,
        requested_part_number=req.requested_part_number,
        normalized_part_number=req.normalized_part_number,
        part_name=req.part_name,
        requested_quantity=req.requested_quantity,
        urgency=req.urgency,
        notes=req.notes,
        status=req.status,
        created_at=req.created_at,
        updated_at=req.updated_at,
        matches=[build_buyer_match_response(m) for m in req.matches],
    )


def build_supplier_request_response(match: ShieldMatch) -> ShieldSupplierRequestResponse:
    """Serialize an incoming ShieldMatch for the supplier without leaking buyer identity."""
    req = match.shield_request
    mutual = is_mutually_approved(match)
    revealed: Optional[ShieldRevealedContact] = (
        _build_revealed_contact(req.buyer_org) if mutual else None
    )
    anon_buyer_label = f"Factory Partner #{str(req.id)[:4].upper()}"
    return ShieldSupplierRequestResponse(
        match_id=match.id,
        shield_request_id=req.id,
        anonymous_buyer_label=anon_buyer_label,
        requested_part_number=req.requested_part_number,
        requested_part_name=req.part_name,
        requested_quantity=req.requested_quantity,
        urgency=req.urgency,
        notes=req.notes,
        match_type=match.match_type,
        availability_band=match.availability_band,
        condition=match.condition,
        introduction_status=match.introduction_status,
        buyer_consent=match.buyer_consent,
        supplier_consent=match.supplier_consent,
        mutual_approval=mutual,
        buyer_note=match.buyer_note,
        supplier_note=match.supplier_note,
        created_at=match.created_at,
        revealed_at=match.revealed_at if mutual else None,
        revealed_contact=revealed,
    )


def list_buyer_requests(db: Session, current_user: User) -> List[ShieldRequest]:
    """Return ShieldRequests strictly scoped to current_user.organization_id."""
    stmt = (
        select(ShieldRequest)
        .options(
            joinedload(ShieldRequest.matches).joinedload(ShieldMatch.part),
            joinedload(ShieldRequest.matches).joinedload(ShieldMatch.supplier_org),
        )
        .where(ShieldRequest.buyer_org_id == current_user.organization_id)
        .order_by(ShieldRequest.created_at.desc())
    )
    return list(db.execute(stmt).unique().scalars().all())


def get_buyer_request(db: Session, request_id: UUID, current_user: User) -> ShieldRequest:
    """Fetch a single ShieldRequest enforcing strict buyer organization isolation."""
    stmt = (
        select(ShieldRequest)
        .options(
            joinedload(ShieldRequest.matches).joinedload(ShieldMatch.part),
            joinedload(ShieldRequest.matches).joinedload(ShieldMatch.supplier_org),
        )
        .where(ShieldRequest.id == request_id)
    )
    req = db.execute(stmt).unique().scalar_one_or_none()
    if req is None:
        raise not_found("SHIELD_REQUEST_NOT_FOUND", "Shield request not found.")
    ensure_org_access(current_user, req.buyer_org_id, allow_network_admin=False)
    return req


def _normalize_text_tokens(text: str) -> Set[str]:
    """Normalize a part name/description into lowercase alphanumeric tokens."""
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in (text or ""))
    return {tok for tok in cleaned.split() if len(tok) >= 2}


def _classify_inventory_match(
    *,
    inv: Inventory,
    part: Part,
    raw_pn: Optional[str],
    norm_pn: Optional[str],
    req_tokens: Set[str],
    alias_norm_map: Dict[UUID, Set[str]],
    exact_target_parts: List[Part],
) -> Optional[ShieldMatchType]:
    """Classify an inventory item against a ShieldRequest without leaking raw data."""
    canon_pn_raw = (part.canonical_part_number or "").strip().upper()
    canon_pn_norm = normalize_part_number(part.canonical_part_number)
    orig_pn_raw = (inv.original_part_number or "").strip().upper()
    orig_pn_norm = normalize_part_number(inv.original_part_number)
    part_aliases = alias_norm_map.get(part.id, set())

    if raw_pn:
        raw_upper = raw_pn.strip().upper()
        if canon_pn_raw == raw_upper or orig_pn_raw == raw_upper:
            return ShieldMatchType.EXACT_PART_NUMBER

    if norm_pn:
        if canon_pn_norm == norm_pn or orig_pn_norm == norm_pn or norm_pn in part_aliases:
            return ShieldMatchType.NORMALIZED_PART_NUMBER

    part_tokens = _normalize_text_tokens(f"{part.name} {inv.original_name}")
    if req_tokens and part_tokens:
        overlap = req_tokens & part_tokens
        ratio = len(overlap) / max(1, len(req_tokens))
        if ratio >= 0.75:
            if norm_pn is None:
                return ShieldMatchType.PART_NAME_MATCH
            return ShieldMatchType.POTENTIAL_ALTERNATIVE

    # Potential alternative: same category as an exact/normalized target part or >= 2 meaningful token overlap
    for target in exact_target_parts:
        if target.id != part.id and target.category == part.category:
            return ShieldMatchType.POTENTIAL_ALTERNATIVE

    if req_tokens and part_tokens and len(req_tokens & part_tokens) >= 2:
        return ShieldMatchType.POTENTIAL_ALTERNATIVE

    return None


def create_shield_request(
    db: Session,
    payload: ShieldRequestCreate,
    current_user: User,
) -> ShieldRequest:
    """Create a private Shield request and run anonymous internal inventory matching."""
    buyer_org = db.execute(
        select(Organization).where(Organization.id == current_user.organization_id)
    ).scalar_one_or_none()
    if buyer_org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Caller organization not found.")
    if buyer_org.verification_status != VerificationStatus.VERIFIED:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "ORG_NOT_VERIFIED",
            "Only verified organizations can submit Shield discovery requests.",
        )

    raw_pn = payload.part_number.strip() if payload.part_number and payload.part_number.strip() else None
    norm_pn = normalize_part_number(raw_pn) if raw_pn else None
    req_tokens = _normalize_text_tokens(payload.part_name)

    req = ShieldRequest(
        id=uuid4(),
        buyer_org_id=current_user.organization_id,
        created_by_user_id=current_user.id,
        requested_part_number=raw_pn,
        normalized_part_number=norm_pn,
        part_name=payload.part_name.strip(),
        requested_quantity=payload.requested_quantity,
        urgency=payload.urgency,
        notes=payload.notes.strip() if payload.notes and payload.notes.strip() else None,
        status=ShieldRequestStatus.OPEN,
    )
    db.add(req)
    db.flush()

    # Load verified external inventory internally (never exposed directly to caller)
    inv_stmt = (
        select(Inventory)
        .join(Organization, Inventory.organization_id == Organization.id)
        .options(joinedload(Inventory.part), joinedload(Inventory.organization))
        .where(
            Inventory.organization_id != current_user.organization_id,
            Inventory.verification_status == InventoryVerificationStatus.VERIFIED,
            Organization.verification_status == VerificationStatus.VERIFIED,
            Organization.is_discoverable.is_(True),
        )
    )
    candidates = list(db.execute(inv_stmt).unique().scalars().all())

    # Preload aliases for candidate parts
    part_ids = {c.part_id for c in candidates}
    alias_norm_map: Dict[UUID, Set[str]] = {}
    if part_ids:
        aliases = db.execute(select(PartAlias).where(PartAlias.part_id.in_(part_ids))).scalars().all()
        for al in aliases:
            norm_al = normalize_part_number(al.alias_part_number)
            if norm_al:
                alias_norm_map.setdefault(al.part_id, set()).add(norm_al)

    # Identify target parts if part_number matches a canonical part for alternative classification
    exact_target_parts: List[Part] = []
    if norm_pn:
        all_parts = {c.part for c in candidates if c.part is not None}
        for p in all_parts:
            if normalize_part_number(p.canonical_part_number) == norm_pn or norm_pn in alias_norm_map.get(p.id, set()):
                exact_target_parts.append(p)

    tier_order = {
        ShieldMatchType.EXACT_PART_NUMBER: 0,
        ShieldMatchType.NORMALIZED_PART_NUMBER: 1,
        ShieldMatchType.PART_NAME_MATCH: 2,
        ShieldMatchType.POTENTIAL_ALTERNATIVE: 3,
    }

    scored_matches: List[Tuple[int, int, ShieldMatch]] = []
    for idx, inv in enumerate(candidates, start=1):
        free_qty = inv.free_quantity
        if free_qty <= 0:
            continue

        match_type = _classify_inventory_match(
            inv=inv,
            part=inv.part,
            raw_pn=raw_pn,
            norm_pn=norm_pn,
            req_tokens=req_tokens,
            alias_norm_map=alias_norm_map,
            exact_target_parts=exact_target_parts,
        )
        if match_type is None:
            continue

        band = (
            ShieldAvailabilityBand.SUFFICIENT
            if free_qty >= payload.requested_quantity
            else ShieldAvailabilityBand.PARTIAL
        )
        band_rank = 0 if band == ShieldAvailabilityBand.SUFFICIENT else 1

        match_row = ShieldMatch(
            id=uuid4(),
            shield_request_id=req.id,
            supplier_org_id=inv.organization_id,
            inventory_id=inv.id,
            part_id=inv.part_id,
            match_type=match_type,
            availability_band=band,
            condition=inv.condition,
            region_label=format_coarse_region(inv.organization),
            anonymous_label=f"Verified Partner #{len(scored_matches) + 1:02d}",
            introduction_status=ShieldIntroductionStatus.DISCOVERED,
            buyer_consent=ShieldConsentStatus.PENDING,
            supplier_consent=ShieldConsentStatus.PENDING,
        )
        scored_matches.append((tier_order[match_type], band_rank, match_row))

    scored_matches.sort(key=lambda item: (item[0], item[1]))
    for idx, (_, _, match_row) in enumerate(scored_matches, start=1):
        match_row.anonymous_label = f"Verified Partner #{idx:02d}"
        db.add(match_row)

    db.commit()
    return get_buyer_request(db, req.id, current_user)


def _get_match_with_relations(db: Session, match_id: UUID) -> ShieldMatch:
    stmt = (
        select(ShieldMatch)
        .options(
            joinedload(ShieldMatch.shield_request).joinedload(ShieldRequest.buyer_org),
            joinedload(ShieldMatch.supplier_org),
            joinedload(ShieldMatch.part),
        )
        .where(ShieldMatch.id == match_id)
    )
    match = db.execute(stmt).unique().scalar_one_or_none()
    if match is None:
        raise not_found("SHIELD_MATCH_NOT_FOUND", "Shield match not found.")
    return match


def request_introduction(
    db: Session,
    match_id: UUID,
    note: Optional[str],
    current_user: User,
) -> ShieldMatch:
    """Buyer factory requests an anonymous introduction to a matched supplier."""
    match = _get_match_with_relations(db, match_id)
    ensure_org_access(current_user, match.shield_request.buyer_org_id, allow_network_admin=False)

    if match.introduction_status != ShieldIntroductionStatus.DISCOVERED:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_STATE_TRANSITION",
            f"Introduction cannot be requested from status {match.introduction_status.value}.",
        )

    match.introduction_status = ShieldIntroductionStatus.INTRO_REQUESTED
    match.buyer_note = note.strip() if note and note.strip() else None
    db.commit()
    return _get_match_with_relations(db, match.id)


def list_supplier_incoming_requests(db: Session, current_user: User) -> List[ShieldMatch]:
    """List incoming anonymous introduction requests for the authenticated supplier."""
    stmt = (
        select(ShieldMatch)
        .options(
            joinedload(ShieldMatch.shield_request).joinedload(ShieldRequest.buyer_org),
            joinedload(ShieldMatch.supplier_org),
            joinedload(ShieldMatch.part),
        )
        .where(
            ShieldMatch.supplier_org_id == current_user.organization_id,
            ShieldMatch.introduction_status != ShieldIntroductionStatus.DISCOVERED,
        )
        .order_by(ShieldMatch.updated_at.desc())
    )
    return list(db.execute(stmt).unique().scalars().all())


def respond_to_introduction(
    db: Session,
    match_id: UUID,
    *,
    accept: bool,
    note: Optional[str],
    current_user: User,
) -> ShieldMatch:
    """Supplier accepts or rejects an anonymous introduction request."""
    match = _get_match_with_relations(db, match_id)
    ensure_org_access(current_user, match.supplier_org_id, allow_network_admin=False)

    if match.introduction_status != ShieldIntroductionStatus.INTRO_REQUESTED:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_STATE_TRANSITION",
            f"Cannot respond to introduction in status {match.introduction_status.value}.",
        )

    match.introduction_status = (
        ShieldIntroductionStatus.SUPPLIER_ACCEPTED
        if accept
        else ShieldIntroductionStatus.SUPPLIER_REJECTED
    )
    if note and note.strip():
        match.supplier_note = note.strip()
    db.commit()
    return _get_match_with_relations(db, match.id)


def _apply_consent_update(match: ShieldMatch, note: Optional[str], *, is_buyer: bool) -> None:
    if note and note.strip():
        if is_buyer:
            match.buyer_note = note.strip()
        else:
            match.supplier_note = note.strip()

    if (
        match.buyer_consent == ShieldConsentStatus.DECLINED
        or match.supplier_consent == ShieldConsentStatus.DECLINED
    ):
        match.introduction_status = ShieldIntroductionStatus.DECLINED
        match.revealed_at = None
    elif (
        match.buyer_consent == ShieldConsentStatus.APPROVED
        and match.supplier_consent == ShieldConsentStatus.APPROVED
    ):
        match.introduction_status = ShieldIntroductionStatus.MUTUALLY_APPROVED
        if match.revealed_at is None:
            match.revealed_at = datetime.now(timezone.utc)


def submit_buyer_consent(
    db: Session,
    match_id: UUID,
    *,
    approved: bool,
    note: Optional[str],
    current_user: User,
) -> ShieldMatch:
    """Buyer factory approves or declines identity disclosure after supplier acceptance."""
    match = _get_match_with_relations(db, match_id)
    ensure_org_access(current_user, match.shield_request.buyer_org_id, allow_network_admin=False)

    if match.introduction_status not in (
        ShieldIntroductionStatus.SUPPLIER_ACCEPTED,
        ShieldIntroductionStatus.MUTUALLY_APPROVED,
    ):
        raise AppException(
            status.HTTP_409_CONFLICT,
            "CONSENT_NOT_ALLOWED",
            f"Buyer consent requires supplier acceptance first (current status: {match.introduction_status.value}).",
        )

    match.buyer_consent = ShieldConsentStatus.APPROVED if approved else ShieldConsentStatus.DECLINED
    _apply_consent_update(match, note, is_buyer=True)
    db.commit()
    return _get_match_with_relations(db, match.id)


def submit_supplier_consent(
    db: Session,
    match_id: UUID,
    *,
    approved: bool,
    note: Optional[str],
    current_user: User,
) -> ShieldMatch:
    """Supplier factory approves or declines identity disclosure after accepting introduction."""
    match = _get_match_with_relations(db, match_id)
    ensure_org_access(current_user, match.supplier_org_id, allow_network_admin=False)

    if match.introduction_status not in (
        ShieldIntroductionStatus.SUPPLIER_ACCEPTED,
        ShieldIntroductionStatus.MUTUALLY_APPROVED,
    ):
        raise AppException(
            status.HTTP_409_CONFLICT,
            "CONSENT_NOT_ALLOWED",
            f"Supplier consent requires prior acceptance (current status: {match.introduction_status.value}).",
        )

    match.supplier_consent = ShieldConsentStatus.APPROVED if approved else ShieldConsentStatus.DECLINED
    _apply_consent_update(match, note, is_buyer=False)
    db.commit()
    return _get_match_with_relations(db, match.id)
