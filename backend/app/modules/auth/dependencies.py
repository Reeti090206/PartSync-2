from typing import Callable
from uuid import UUID

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import AppException
from app.core.security import decode_access_token
from app.db.enums import UserRole
from app.db.session import get_db
from app.modules.auth.models import User

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate Bearer JWT and return the active authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "AUTHENTICATION_REQUIRED",
            "Missing or invalid Authorization Bearer token.",
        )

    claims = decode_access_token(credentials.credentials)
    try:
        user_id = UUID(str(claims["sub"]))
    except ValueError as exc:
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "INVALID_TOKEN",
            "Invalid authentication token.",
        ) from exc

    user = (
        db.execute(
            select(User)
            .options(joinedload(User.organization))
            .where(User.id == user_id)
        )
        .scalar_one_or_none()
    )
    if user is None:
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "INVALID_TOKEN",
            "Invalid authentication token.",
        )
    if not user.is_active:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "USER_INACTIVE",
            "User account is inactive.",
        )
    return user


def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Return authenticated User if Bearer token is provided, or None if unauthenticated.
    Rejects malformed, invalid, or expired tokens with 401.
    """
    if credentials is None:
        return None
    return get_current_user(credentials=credentials, db=db)


def require_roles(*allowed_roles: UserRole) -> Callable[[User], User]:
    """Dependency factory enforcing one of the specified user roles."""

    def _check_role(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "INSUFFICIENT_PERMISSIONS",
                "You do not have permission to perform this action.",
            )
        return current_user

    return _check_role


require_owner = require_roles(UserRole.ORG_ADMIN, UserRole.NETWORK_ADMIN)
require_member_or_above = require_roles(
    UserRole.ORG_USER, UserRole.ORG_ADMIN, UserRole.NETWORK_ADMIN
)
require_network_admin = require_roles(UserRole.NETWORK_ADMIN)
