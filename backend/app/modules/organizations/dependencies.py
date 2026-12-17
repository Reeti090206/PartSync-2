from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from fastapi import Header, status

from app.core.exceptions import AppException
from app.db.enums import UserRole


@dataclass(frozen=True)
class CallerContext:
    """Temporary Checkpoint 2.4 caller context (replaced by JWT get_current_user in Phase 3)."""

    role: Optional[UserRole] = None
    organization_id: Optional[UUID] = None
    user_id: Optional[UUID] = None

    @property
    def is_authenticated(self) -> bool:
        return self.role is not None

    @property
    def is_network_admin(self) -> bool:
        return self.role == UserRole.NETWORK_ADMIN


def get_caller_context(
    x_user_role: Optional[str] = Header(default=None, alias="X-User-Role"),
    x_organization_id: Optional[str] = Header(default=None, alias="X-Organization-Id"),
    x_user_id: Optional[str] = Header(default=None, alias="X-User-Id"),
) -> CallerContext:
    """Parse optional caller context headers for role-based authorization."""
    role: Optional[UserRole] = None
    org_id: Optional[UUID] = None
    user_id: Optional[UUID] = None

    if x_user_role:
        try:
            role = UserRole(x_user_role.strip().upper())
        except ValueError as exc:
            raise AppException(
                status.HTTP_401_UNAUTHORIZED,
                "INVALID_AUTH_CONTEXT",
                "Invalid X-User-Role header.",
            ) from exc

    if x_organization_id:
        try:
            org_id = UUID(x_organization_id.strip())
        except ValueError as exc:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ORGANIZATION_ID",
                "Invalid X-Organization-Id header.",
            ) from exc

    if x_user_id:
        try:
            user_id = UUID(x_user_id.strip())
        except ValueError as exc:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_USER_ID",
                "Invalid X-User-Id header.",
            ) from exc

    return CallerContext(role=role, organization_id=org_id, user_id=user_id)
