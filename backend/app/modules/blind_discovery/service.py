"""Service layer for Blind Inventory Discovery organization privacy preferences."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, not_found
from app.core.rbac import ensure_org_access, ensure_owner_or_admin
from app.db.enums import OrgType, VerificationStatus
from app.modules.auth.models import User
from app.modules.blind_discovery.schemas import (
    BlindDiscoveryPreferencesResponse,
    BlindDiscoveryPreferencesUpdateRequest,
)
from app.modules.organizations.models import Organization

BLIND_DISCOVERY_ELIGIBLE_ORG_TYPES = {OrgType.FACTORY, OrgType.SUPPLIER, OrgType.REPAIR_SHOP}


def build_preferences_response(org: Organization) -> BlindDiscoveryPreferencesResponse:
    """Serialize organization Blind Inventory Discovery privacy preferences without exposing inventory."""
    return BlindDiscoveryPreferencesResponse(
        organization_id=org.id,
        blind_discovery_enabled=bool(org.blind_discovery_enabled),
        blind_allow_exact_match=bool(org.blind_allow_exact_match),
        blind_allow_potential_match=bool(org.blind_allow_potential_match),
        blind_min_order_quantity=int(org.blind_min_order_quantity),
        blind_permitted_categories=list(org.blind_permitted_categories or []),
        updated_at=org.updated_at,
    )


def get_organization_preferences(
    db: Session,
    org_id: UUID,
    current_user: User,
) -> Organization:
    """Return blind discovery preferences for the caller's own org (or any org for NETWORK_ADMIN)."""
    ensure_org_access(current_user, org_id, allow_network_admin=True)
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization was not found.")
    return org


def update_organization_preferences(
    db: Session,
    org_id: UUID,
    payload: BlindDiscoveryPreferencesUpdateRequest,
    current_user: User,
) -> Organization:
    """Update blind discovery preferences (restricted to owning ORG_ADMIN or NETWORK_ADMIN)."""
    ensure_owner_or_admin(current_user, org_id)

    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization was not found.")

    if org.org_type not in BLIND_DISCOVERY_ELIGIBLE_ORG_TYPES:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "BLIND_DISCOVERY_UNSUPPORTED_ORG_TYPE",
            "Blind discovery preferences are only available for Factory, Supplier, and Repair Shop organizations.",
        )

    updates = payload.model_dump(exclude_unset=True)

    effective_enabled = updates.get("blind_discovery_enabled", org.blind_discovery_enabled)
    effective_exact = updates.get("blind_allow_exact_match", org.blind_allow_exact_match)
    effective_potential = updates.get("blind_allow_potential_match", org.blind_allow_potential_match)

    if effective_enabled and not (effective_exact or effective_potential):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_BLIND_MATCH_PREFERENCES",
            "Enable at least one request type (exact-match or potential-match) when participating in blind discovery.",
        )

    for field, value in updates.items():
        setattr(org, field, value)

    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def is_org_eligible_for_blind_discovery(
    org: Organization,
    *,
    match_type: str = "EXACT",
    requested_quantity: Optional[int] = None,
    category: Optional[str] = None,
) -> bool:
    """Reusable privacy gate excluding disabled or non-matching organizations from blind discovery."""
    if org.org_type not in BLIND_DISCOVERY_ELIGIBLE_ORG_TYPES:
        return False
    if org.verification_status != VerificationStatus.VERIFIED:
        return False
    if not bool(org.blind_discovery_enabled):
        return False

    normalized_match = match_type.strip().upper()
    if normalized_match == "EXACT" and not bool(org.blind_allow_exact_match):
        return False
    if normalized_match in {"POTENTIAL", "POTENTIAL_ALTERNATIVE"} and not bool(
        org.blind_allow_potential_match
    ):
        return False

    if requested_quantity is not None and requested_quantity < int(org.blind_min_order_quantity):
        return False

    permitted = org.blind_permitted_categories or []
    if permitted and category is not None:
        allowed_lower = {c.strip().casefold() for c in permitted if isinstance(c, str) and c.strip()}
        if allowed_lower and category.strip().casefold() not in allowed_lower:
            return False

    return True
