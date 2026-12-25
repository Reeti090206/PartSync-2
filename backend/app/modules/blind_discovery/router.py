from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.blind_discovery import service
from app.modules.blind_discovery.schemas import (
    AcceptOfferResponse,
    BlindDiscoveryPreferencesResponse,
    BlindDiscoveryPreferencesUpdateRequest,
    BlindOfferCreateRequest,
    BlindRequestCreateRequest,
    BlindRequestDecisionRequest,
    BlindRequestListResponse,
    BlindRequestResponse,
    BlindSearchRequest,
    BlindSearchResponse,
)

router = APIRouter(tags=["Blind Discovery"])


# --- Phase 1: Organization Privacy Preferences ---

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
        raise AppException(status.HTTP_400_BAD_REQUEST, "ORGANIZATION_REQUIRED", "User must belong to an organization.")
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
        raise AppException(status.HTTP_400_BAD_REQUEST, "ORGANIZATION_REQUIRED", "User must belong to an organization.")
    org = service.update_organization_preferences(db, current_user.organization_id, payload, current_user)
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


# --- Step 2: Anonymous Inventory Discovery ---

@router.post(
    "/api/v1/blind-discovery/search",
    response_model=BlindSearchResponse,
    summary="Search eligible blind inventory anonymously (no identity, SKU, exact qty, coords, or contact)",
)
def blind_search(
    payload: BlindSearchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindSearchResponse:
    return service.search_blind_inventory(db, payload, current_user)


# --- Step 3: Anonymous Procurement Requests & Offers ---

@router.post(
    "/api/v1/blind-discovery/requests",
    response_model=BlindRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Send an anonymous procurement request against an opaque supplier reference",
)
def create_request(
    payload: BlindRequestCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.create_blind_request(db, payload, current_user)


@router.get(
    "/api/v1/blind-discovery/requests",
    response_model=BlindRequestListResponse,
    summary="List buyer's sent and/or supplier's incoming anonymous requests",
)
def list_requests(
    role: Optional[str] = Query(default=None, pattern="^(BUYER|SUPPLIER)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestListResponse:
    return service.list_blind_requests(db, current_user, role_filter=role)


@router.get(
    "/api/v1/blind-discovery/requests/{request_id}",
    response_model=BlindRequestResponse,
    summary="Get a single blind request (masked until mutual identity disclosure)",
)
def get_request(
    request_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.get_blind_request(db, request_id, current_user)


@router.post(
    "/api/v1/blind-discovery/requests/{request_id}/respond",
    response_model=BlindRequestResponse,
    summary="Supplier accepts or rejects an incoming anonymous request",
)
def respond_request(
    request_id: UUID,
    payload: BlindRequestDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.respond_to_blind_request(db, request_id, payload.action, current_user)


@router.post(
    "/api/v1/blind-discovery/requests/{request_id}/offers",
    response_model=BlindRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Supplier submits an anonymous offer against a blind request",
)
def submit_offer(
    request_id: UUID,
    payload: BlindOfferCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.submit_blind_offer(db, request_id, payload, current_user)


# --- Step 4: Mutual Identity Disclosure ---

@router.post(
    "/api/v1/blind-discovery/requests/{request_id}/disclosure/request",
    response_model=BlindRequestResponse,
    summary="Either participant requests mutual identity disclosure",
)
def request_disclosure(
    request_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.request_identity_disclosure(db, request_id, current_user)


@router.post(
    "/api/v1/blind-discovery/requests/{request_id}/disclosure/approve",
    response_model=BlindRequestResponse,
    summary="Approve mutual identity disclosure (reveals ONLY once both parties approve)",
)
def approve_disclosure(
    request_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.approve_identity_disclosure(db, request_id, current_user)


@router.post(
    "/api/v1/blind-discovery/requests/{request_id}/disclosure/reject",
    response_model=BlindRequestResponse,
    summary="Reject mutual identity disclosure (identities remain hidden)",
)
def reject_disclosure(
    request_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> BlindRequestResponse:
    return service.reject_identity_disclosure(db, request_id, current_user)


# --- Step 5: Offer Acceptance & Atomic Stock Reservation ---

@router.post(
    "/api/v1/blind-discovery/offers/{offer_id}/accept",
    response_model=AcceptOfferResponse,
    summary="Buyer accepts a blind offer, atomically reserves stock, and creates a PurchaseOrder",
)
def accept_offer(
    offer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AcceptOfferResponse:
    return service.accept_blind_offer(db, offer_id, current_user)
