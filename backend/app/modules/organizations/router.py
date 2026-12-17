from typing import List, Optional, Union
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.pagination import PaginatedResponse
from app.db.enums import OrgType, VerificationStatus
from app.db.session import get_db
from app.modules.organizations import service
from app.modules.organizations.dependencies import CallerContext, get_caller_context
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationDetail,
    OrganizationPublic,
    OrganizationUpdate,
    OrganizationVerifyRequest,
    VerificationLogResponse,
)

router = APIRouter(tags=["Organizations"])


@router.post(
    "/api/v1/organizations",
    response_model=OrganizationDetail,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new Factory, Supplier, or Repair Shop",
)
def register_organization(
    payload: OrganizationCreate,
    db: Session = Depends(get_db),
) -> OrganizationDetail:
    org = service.register_organization(db, payload)
    return OrganizationDetail.model_validate(org)


@router.get(
    "/api/v1/organizations",
    response_model=PaginatedResponse[Union[OrganizationDetail, OrganizationPublic]],
    summary="List organizations (filtered by role and visibility)",
)
def list_organizations(
    org_type: Optional[OrgType] = Query(default=None),
    verification_status: Optional[VerificationStatus] = Query(default=None),
    city: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(get_caller_context),
) -> PaginatedResponse[Union[OrganizationDetail, OrganizationPublic]]:
    items, total = service.list_organizations(
        db=db,
        caller=caller,
        org_type=org_type,
        verification_status=verification_status,
        city=city,
        page=page,
        page_size=page_size,
    )
    schema_cls = OrganizationDetail if caller.is_network_admin else OrganizationPublic
    return PaginatedResponse(
        items=[schema_cls.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/v1/organizations/{org_id}",
    response_model=Union[OrganizationDetail, OrganizationPublic],
    summary="Get organization details (public summary or private detail based on authorization)",
)
def get_organization(
    org_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(get_caller_context),
) -> Union[OrganizationDetail, OrganizationPublic]:
    org, include_private = service.get_organization_by_id(db, org_id, caller)
    if include_private:
        return OrganizationDetail.model_validate(org)
    return OrganizationPublic.model_validate(org)


@router.patch(
    "/api/v1/organizations/me",
    response_model=OrganizationDetail,
    summary="Update caller's own organization",
)
def update_my_organization(
    payload: OrganizationUpdate,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(get_caller_context),
) -> OrganizationDetail:
    if caller.organization_id is None:
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "AUTHENTICATION_REQUIRED",
            "Caller organization context is required.",
        )
    org = service.update_organization(db, caller.organization_id, payload, caller)
    return OrganizationDetail.model_validate(org)


@router.patch(
    "/api/v1/organizations/{org_id}",
    response_model=OrganizationDetail,
    summary="Update organization by ID (owning ORG_ADMIN or NETWORK_ADMIN)",
)
def update_organization(
    org_id: UUID,
    payload: OrganizationUpdate,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(get_caller_context),
) -> OrganizationDetail:
    org = service.update_organization(db, org_id, payload, caller)
    return OrganizationDetail.model_validate(org)


@router.post(
    "/api/v1/admin/organizations/{org_id}/verify",
    response_model=OrganizationDetail,
    summary="Verify, reject, or suspend an organization (NETWORK_ADMIN only)",
)
def verify_organization(
    org_id: UUID,
    payload: OrganizationVerifyRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(get_caller_context),
) -> OrganizationDetail:
    org = service.verify_organization(db, org_id, payload, caller)
    return OrganizationDetail.model_validate(org)


@router.get(
    "/api/v1/admin/organizations/{org_id}/verification-logs",
    response_model=List[VerificationLogResponse],
    summary="Get verification audit logs for an organization (NETWORK_ADMIN only)",
)
def list_verification_logs(
    org_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(get_caller_context),
) -> List[VerificationLogResponse]:
    logs = service.list_verification_logs(db, org_id, caller)
    return [VerificationLogResponse.model_validate(log) for log in logs]
