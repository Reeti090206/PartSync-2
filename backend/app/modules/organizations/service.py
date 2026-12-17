from typing import List, Optional, Tuple
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, not_found
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization, VerificationLog
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationUpdate,
    OrganizationVerifyRequest,
)


def _build_point_wkt(longitude: float, latitude: float) -> str:
    return f"POINT({longitude} {latitude})"


def register_organization(db: Session, payload: OrganizationCreate) -> Organization:
    """Register a new Factory, Supplier, or Repair Shop with PENDING verification."""
    existing = db.execute(
        select(Organization).where(
            func.lower(Organization.name) == payload.name.lower(),
            func.lower(Organization.city) == payload.city.lower(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "ORGANIZATION_EXISTS",
            f"Organization '{payload.name}' in '{payload.city}' is already registered.",
        )

    org = Organization(
        id=uuid4(),
        name=payload.name,
        org_type=payload.org_type,
        verification_status=VerificationStatus.PENDING,
        address=payload.address,
        city=payload.city,
        state=payload.state,
        country=payload.country,
        postal_code=payload.postal_code,
        latitude=payload.latitude,
        longitude=payload.longitude,
        location=_build_point_wkt(payload.longitude, payload.latitude),
        contact_email=str(payload.contact_email).lower(),
        contact_phone=payload.contact_phone,
        is_synthetic=payload.is_synthetic,
    )
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def list_organizations(
    db: Session,
    caller: CallerContext,
    org_type: Optional[OrgType] = None,
    verification_status: Optional[VerificationStatus] = None,
    city: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> Tuple[List[Organization], int]:
    """List organizations according to caller authorization rules."""
    if verification_status is not None and verification_status != VerificationStatus.VERIFIED:
        if not caller.is_network_admin:
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "INSUFFICIENT_PERMISSIONS",
                "Only network administrators can filter non-verified organizations.",
            )

    query = select(Organization)

    if not caller.is_network_admin:
        if caller.organization_id is not None:
            query = query.where(
                or_(
                    Organization.verification_status == VerificationStatus.VERIFIED,
                    Organization.id == caller.organization_id,
                )
            )
        else:
            query = query.where(Organization.verification_status == VerificationStatus.VERIFIED)

    if org_type is not None:
        query = query.where(Organization.org_type == org_type)
    if verification_status is not None:
        query = query.where(Organization.verification_status == verification_status)
    if city:
        query = query.where(func.lower(Organization.city) == city.strip().lower())

    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    items = (
        db.execute(
            query.order_by(Organization.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(items), int(total)


def get_organization_by_id(
    db: Session,
    org_id: UUID,
    caller: CallerContext,
) -> Tuple[Organization, bool]:
    """Fetch organization and return (org, include_private_details)."""
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization not found.")

    is_owner = caller.organization_id is not None and caller.organization_id == org.id
    include_private = caller.is_network_admin or is_owner

    if org.verification_status != VerificationStatus.VERIFIED and not include_private:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "ORGANIZATION_NOT_VISIBLE",
            "Unverified organization details are restricted to its members and administrators.",
        )

    return org, include_private


def update_organization(
    db: Session,
    org_id: UUID,
    payload: OrganizationUpdate,
    caller: CallerContext,
) -> Organization:
    """Update organization details (restricted to owning ORG_ADMIN or NETWORK_ADMIN)."""
    if not caller.is_authenticated:
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "AUTHENTICATION_REQUIRED",
            "Authentication context is required to update an organization.",
        )

    is_owning_admin = (
        caller.role == UserRole.ORG_ADMIN
        and caller.organization_id is not None
        and caller.organization_id == org_id
    )
    if not (caller.is_network_admin or is_owning_admin):
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "INSUFFICIENT_PERMISSIONS",
            "Only the organization's admin or a network administrator can update this organization.",
        )

    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization not found.")

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_UPDATE",
            "At least one updatable field must be provided.",
        )

    for field, value in updates.items():
        if field == "contact_email" and value is not None:
            setattr(org, field, str(value).lower())
        else:
            setattr(org, field, value)

    if "latitude" in updates or "longitude" in updates:
        org.location = _build_point_wkt(org.longitude, org.latitude)

    db.commit()
    db.refresh(org)
    return org


def verify_organization(
    db: Session,
    org_id: UUID,
    payload: OrganizationVerifyRequest,
    caller: CallerContext,
) -> Organization:
    """Update organization verification status (NETWORK_ADMIN only) and record audit log."""
    if not caller.is_authenticated:
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "AUTHENTICATION_REQUIRED",
            "Administrator authentication is required.",
        )
    if not caller.is_network_admin:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "INSUFFICIENT_PERMISSIONS",
            "Only network administrators can change verification status.",
        )

    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization not found.")

    previous_status = org.verification_status
    if previous_status == payload.new_status:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_STATUS_TRANSITION",
            f"Organization is already {payload.new_status.value}.",
        )

    org.verification_status = payload.new_status

    if caller.user_id is not None:
        log = VerificationLog(
            id=uuid4(),
            organization_id=org.id,
            admin_user_id=caller.user_id,
            previous_status=previous_status,
            new_status=payload.new_status,
            reason=payload.reason,
        )
        db.add(log)

    db.commit()
    db.refresh(org)
    return org


def list_verification_logs(
    db: Session,
    org_id: UUID,
    caller: CallerContext,
) -> List[VerificationLog]:
    """List verification audit logs for an organization (NETWORK_ADMIN only)."""
    if not caller.is_authenticated:
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "AUTHENTICATION_REQUIRED",
            "Administrator authentication is required.",
        )
    if not caller.is_network_admin:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "INSUFFICIENT_PERMISSIONS",
            "Only network administrators can view verification logs.",
        )

    org = db.execute(select(Organization.id).where(Organization.id == org_id)).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Organization not found.")

    logs = (
        db.execute(
            select(VerificationLog)
            .where(VerificationLog.organization_id == org_id)
            .order_by(VerificationLog.created_at.desc())
        )
        .scalars()
        .all()
    )
    return list(logs)
