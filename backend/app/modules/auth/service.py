from datetime import datetime, timezone
from uuid import uuid4

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import AppException, not_found
from app.core.security import create_access_token, hash_password, verify_password
from app.modules.auth.models import User
from app.modules.auth.schemas import UserLoginRequest, UserRegisterRequest
from app.modules.organizations.models import Organization


def register_user(db: Session, payload: UserRegisterRequest) -> tuple[User, str]:
    """Register a user under an existing organization and return (user, jwt_token)."""
    org = db.execute(
        select(Organization).where(Organization.id == payload.organization_id)
    ).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Target organization does not exist.")

    normalized_email = str(payload.email).strip().lower()
    existing_user = db.execute(
        select(User.id).where(func.lower(User.email) == normalized_email)
    ).scalar_one_or_none()
    if existing_user is not None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "EMAIL_EXISTS",
            "An account with this email already exists.",
        )

    user = User(
        id=uuid4(),
        organization_id=org.id,
        email=normalized_email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role=payload.role,
        is_active=True,
        last_login_at=datetime.now(timezone.utc),
    )
    db.add(user)
    db.commit()

    loaded_user = (
        db.execute(
            select(User)
            .options(joinedload(User.organization))
            .where(User.id == user.id)
        )
        .scalar_one()
    )
    token = create_access_token(
        user_id=loaded_user.id,
        organization_id=loaded_user.organization_id,
        role=loaded_user.role.value,
    )
    return loaded_user, token


def authenticate_user(db: Session, payload: UserLoginRequest) -> tuple[User, str]:
    """Verify email/password without leaking account existence and return (user, jwt_token)."""
    normalized_email = str(payload.email).strip().lower()
    user = (
        db.execute(
            select(User)
            .options(joinedload(User.organization))
            .where(func.lower(User.email) == normalized_email)
        )
        .scalar_one_or_none()
    )

    if user is None or not verify_password(payload.password, user.password_hash):
        raise AppException(
            status.HTTP_401_UNAUTHORIZED,
            "INVALID_CREDENTIALS",
            "Invalid email or password.",
        )

    if not user.is_active:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "USER_INACTIVE",
            "User account is inactive.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role.value,
    )
    return user, token
