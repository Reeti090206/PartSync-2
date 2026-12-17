from uuid import UUID

from fastapi import status

from app.core.exceptions import AppException
from app.db.enums import UserRole
from app.modules.auth.models import User

# Canonical role aliases matching PartSync RBAC terminology
ROLE_MEMBER = UserRole.ORG_USER
ROLE_OWNER = UserRole.ORG_ADMIN
ROLE_ADMIN = UserRole.NETWORK_ADMIN


def ensure_org_access(
    actor: User,
    target_org_id: UUID,
    *,
    allow_network_admin: bool = False,
) -> None:
    """Enforce organization-level data isolation in backend services."""
    if allow_network_admin and actor.role == UserRole.NETWORK_ADMIN:
        return
    if actor.organization_id != target_org_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "CROSS_ORGANIZATION_ACCESS_DENIED",
            "You do not have permission to access or modify another organization's resources.",
        )


def ensure_owner_or_admin(actor: User, target_org_id: UUID) -> None:
    """Enforce owner (ORG_ADMIN) within the organization, or NETWORK_ADMIN."""
    if actor.role == UserRole.NETWORK_ADMIN:
        return
    ensure_org_access(actor, target_org_id, allow_network_admin=False)
    if actor.role != UserRole.ORG_ADMIN:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "OWNER_ROLE_REQUIRED",
            "This operation is restricted to organization owners.",
        )
