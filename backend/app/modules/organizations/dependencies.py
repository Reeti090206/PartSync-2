from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from fastapi import Depends

from app.db.enums import UserRole
from app.modules.auth.dependencies import get_optional_current_user
from app.modules.auth.models import User


@dataclass(frozen=True)
class CallerContext:
    """Verified caller context derived strictly from JWT authentication."""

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
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> CallerContext:
    """Build CallerContext strictly from the verified JWT user (or anonymous if unauthenticated)."""
    if current_user is None:
        return CallerContext()
    return CallerContext(
        role=current_user.role,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
    )
