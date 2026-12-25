from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.blind_discovery import service
from app.modules.blind_discovery.schemas import (
    BlindDiscoveryPreferencesResponse,
    BlindDiscoveryPreferencesUpdateRequest,
)

router = APIRouter(tags=["Blind Discovery"])


@router.get(
    "/api/v1/blind-discovery/preferences",
    response_model=BlindDiscoveryPreferencesResponse,
    summary="Get blind discovery privacy preferences for the caller's organization",
)
def get_my_blind_discovery_preferences(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindDiscoveryPreferencesResponse:
    if current_user.organization_id is None:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "ORGANIZATION_REQUIRED",
            "User must belong to an organization to manage blind discovery preferences.",
        )
    org = service.get_organization_preferences(db, current_user.organization_id, current_user)
    return service.build_preferences_response(org)


@router.patch(
    "/api/v1/blind-discovery/preferences",
    response_model=BlindDiscoveryPreferencesResponse,
    summary="Update blind discovery privacy preferences for the caller's organization (ORG_ADMIN only)",
)
def update_my_blind_discovery_preferences(
    payload: BlindDiscoveryPreferencesUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindDiscoveryPreferencesResponse:
    if current_user.organization_id is None:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "ORGANIZATION_REQUIRED",
            "User must belong to an organization to manage blind discovery preferences.",
        )
    org = service.update_organization_preferences(
        db, current_user.organization_id, payload, current_user
    )
    return service.build_preferences_response(org)


@router.get(
    "/api/v1/organizations/{org_id}/blind-discovery/preferences",
    response_model=BlindDiscoveryPreferencesResponse,
    summary="Get blind discovery privacy preferences for an organization (same org or NETWORK_ADMIN)",
)
def get_organization_blind_discovery_preferences(
    org_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindDiscoveryPreferencesResponse:
    org = service.get_organization_preferences(db, org_id, current_user)
    return service.build_preferences_response(org)


@router.patch(
    "/api/v1/organizations/{org_id}/blind-discovery/preferences",
    response_model=BlindDiscoveryPreferencesResponse,
    summary="Update blind discovery privacy preferences by organization ID (owning ORG_ADMIN or NETWORK_ADMIN)",
)
def update_organization_blind_discovery_preferences(
    org_id: UUID,
    payload: BlindDiscoveryPreferencesUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindDiscoveryPreferencesResponse:
    org = service.update_organization_preferences(db, org_id, payload, current_user)
    return service.build_preferences_response(org)
