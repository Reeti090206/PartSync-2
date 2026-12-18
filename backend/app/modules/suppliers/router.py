from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.enums import OrgType
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user, get_optional_current_user
from app.modules.auth.models import User
from app.modules.organizations.dependencies import CallerContext
from app.modules.suppliers import service
from app.modules.suppliers.schemas import (
    SupplierDiscoveryResponse,
    SupplierProfilePublic,
    SupplierProfileSelfResponse,
    SupplierProfileUpdateRequest,
)

router = APIRouter(tags=["Suppliers"])


def _optional_caller(user: Optional[User]) -> Optional[CallerContext]:
    if user is None:
        return None
    return CallerContext(role=user.role, organization_id=user.organization_id, user_id=user.id)


@router.get(
    "/api/v1/suppliers",
    response_model=SupplierDiscoveryResponse,
    summary="Discover verified suppliers",
)
@router.get(
    "/api/suppliers",
    response_model=SupplierDiscoveryResponse,
    include_in_schema=False,
)
def list_suppliers(
    q: Optional[str] = Query(default=None, max_length=200),
    org_type: Optional[OrgType] = Query(default=None),
    category: Optional[str] = Query(default=None, max_length=80),
    manufacturer: Optional[str] = Query(default=None, max_length=80),
    city: Optional[str] = Query(default=None, max_length=100),
    state: Optional[str] = Query(default=None, max_length=100),
    country: Optional[str] = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> SupplierDiscoveryResponse:
    return service.discover_suppliers(
        db,
        q=q,
        org_type=org_type,
        category=category,
        manufacturer=manufacturer,
        city=city,
        state=state,
        country=country,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/v1/suppliers/me",
    response_model=SupplierProfileSelfResponse,
    summary="Get authenticated organization's own supplier discovery profile",
)
@router.get(
    "/api/suppliers/me",
    response_model=SupplierProfileSelfResponse,
    include_in_schema=False,
)
def get_my_supplier_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SupplierProfileSelfResponse:
    return service.get_my_supplier_profile(db, current_user)


@router.patch(
    "/api/v1/suppliers/me",
    response_model=SupplierProfileSelfResponse,
    summary="Update authenticated organization's supplier discovery profile and privacy controls",
)
@router.patch(
    "/api/suppliers/me",
    response_model=SupplierProfileSelfResponse,
    include_in_schema=False,
)
def update_my_supplier_profile(
    payload: SupplierProfileUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SupplierProfileSelfResponse:
    return service.update_my_supplier_profile(db, payload, current_user)


@router.get(
    "/api/v1/suppliers/{supplier_id}",
    response_model=SupplierProfilePublic,
    summary="Get a verified supplier's public profile",
)
@router.get(
    "/api/suppliers/{supplier_id}",
    response_model=SupplierProfilePublic,
    include_in_schema=False,
)
def get_supplier_profile(
    supplier_id: UUID,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> SupplierProfilePublic:
    return service.get_supplier_public_profile(
        db,
        supplier_id,
        caller=_optional_caller(current_user),
    )
