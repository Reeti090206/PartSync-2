"""PartSync Shield privacy-preserving discovery, introduction, and mutual consent service."""

from __future__ import annotations

from typing import List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import not_found
from app.core.rbac import ensure_org_access
from app.db.enums import ShieldConsentStatus
from app.modules.auth.models import User
from app.modules.organizations.models import Organization
from app.modules.shield.models import ShieldMatch, ShieldRequest
from app.modules.shield.schemas import (
    ShieldBuyerMatchResponse,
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
