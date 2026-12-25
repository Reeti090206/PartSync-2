from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.shield import service
from app.modules.shield.schemas import (
    ShieldActionNoteRequest,
    ShieldBuyerMatchResponse,
    ShieldConsentDecisionRequest,
    ShieldRequestCreate,
    ShieldRequestListResponse,
    ShieldRequestResponse,
    ShieldSupplierRequestListResponse,
    ShieldSupplierRequestResponse,
)

router = APIRouter(prefix="/api/v1/shield", tags=["PartSync Shield"])


@router.post(
    "/requests",
    response_model=ShieldRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a private spare-part request and receive anonymous matching results",
)
def create_shield_request(
    payload: ShieldRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldRequestResponse:
    req = service.create_shield_request(db, payload, current_user)
    return service.build_buyer_request_response(req)


@router.get(
    "/requests",
    response_model=ShieldRequestListResponse,
    summary="List private Shield spare-part requests for the authenticated buyer organization",
)
def list_shield_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldRequestListResponse:
    items = service.list_buyer_requests(db, current_user)
    return ShieldRequestListResponse(
        items=[service.build_buyer_request_response(req) for req in items],
        total=len(items),
    )


@router.get(
    "/requests/{request_id}",
    response_model=ShieldRequestResponse,
    summary="Get a private Shield request (strictly buyer-organization isolated)",
)
def get_shield_request(
    request_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldRequestResponse:
    req = service.get_buyer_request(db, request_id, current_user)
    return service.build_buyer_request_response(req)


@router.post(
    "/matches/{match_id}/request-introduction",
    response_model=ShieldBuyerMatchResponse,
    summary="Buyer requests an anonymous introduction to a matched partner",
)
def request_introduction(
    match_id: UUID,
    payload: Optional[ShieldActionNoteRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldBuyerMatchResponse:
    note = payload.note if payload else None
    match = service.request_introduction(db, match_id, note, current_user)
    return service.build_buyer_match_response(match)


@router.get(
    "/incoming",
    response_model=ShieldSupplierRequestListResponse,
    summary="List incoming anonymous introduction requests for the authenticated supplier",
)
def list_incoming_shield_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldSupplierRequestListResponse:
    matches = service.list_supplier_incoming_requests(db, current_user)
    return ShieldSupplierRequestListResponse(
        items=[service.build_supplier_request_response(m) for m in matches],
        total=len(matches),
    )


@router.post(
    "/incoming/{match_id}/accept",
    response_model=ShieldSupplierRequestResponse,
    summary="Supplier accepts an anonymous introduction request (buyer remains anonymous until mutual consent)",
)
def accept_incoming_shield_request(
    match_id: UUID,
    payload: Optional[ShieldActionNoteRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldSupplierRequestResponse:
    note = payload.note if payload else None
    match = service.respond_to_introduction(db, match_id, accept=True, note=note, current_user=current_user)
    return service.build_supplier_request_response(match)


@router.post(
    "/incoming/{match_id}/reject",
    response_model=ShieldSupplierRequestResponse,
    summary="Supplier rejects an anonymous introduction request",
)
def reject_incoming_shield_request(
    match_id: UUID,
    payload: Optional[ShieldActionNoteRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldSupplierRequestResponse:
    note = payload.note if payload else None
    match = service.respond_to_introduction(db, match_id, accept=False, note=note, current_user=current_user)
    return service.build_supplier_request_response(match)


@router.post(
    "/matches/{match_id}/buyer-consent",
    response_model=ShieldBuyerMatchResponse,
    summary="Buyer approves or declines identity disclosure (contact reveals only on mutual approval)",
)
def submit_buyer_consent(
    match_id: UUID,
    payload: ShieldConsentDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldBuyerMatchResponse:
    match = service.submit_buyer_consent(
        db,
        match_id,
        approved=payload.approved,
        note=payload.note,
        current_user=current_user,
    )
    return service.build_buyer_match_response(match)


@router.post(
    "/incoming/{match_id}/supplier-consent",
    response_model=ShieldSupplierRequestResponse,
    summary="Supplier approves or declines identity disclosure (contact reveals only on mutual approval)",
)
def submit_supplier_consent(
    match_id: UUID,
    payload: ShieldConsentDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ShieldSupplierRequestResponse:
    match = service.submit_supplier_consent(
        db,
        match_id,
        approved=payload.approved,
        note=payload.note,
        current_user=current_user,
    )
    return service.build_supplier_request_response(match)
