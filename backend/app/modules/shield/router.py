from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.shield import service
from app.modules.shield.schemas import (
    ShieldRequestCreate,
    ShieldRequestListResponse,
    ShieldRequestResponse,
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
