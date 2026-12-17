from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.db.enums import UserRole
from app.modules.organizations.schemas import OrganizationPublic

SELF_REGISTERABLE_ROLES = {UserRole.ORG_USER, UserRole.ORG_ADMIN}


class UserRegisterRequest(BaseModel):
    """Register a user under an existing organization."""

    organization_id: UUID
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=150)
    role: UserRole = UserRole.ORG_USER

    @field_validator("full_name", mode="before")
    @classmethod
    def strip_full_name(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("full_name cannot be blank.")
            return stripped
        return value

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        has_letter = any(ch.isalpha() for ch in value)
        has_digit = any(ch.isdigit() for ch in value)
        if not (has_letter and has_digit):
            raise ValueError("Password must contain at least one letter and one digit.")
        return value

    @field_validator("role", mode="before")
    @classmethod
    def normalize_role_alias(cls, value: object) -> UserRole:
        if isinstance(value, UserRole):
            parsed = value
        elif isinstance(value, str):
            raw = value.strip().upper()
            alias_map = {
                "MEMBER": UserRole.ORG_USER,
                "OWNER": UserRole.ORG_ADMIN,
                "ADMIN": UserRole.NETWORK_ADMIN,
            }
            parsed = alias_map.get(raw) or UserRole(raw)
        else:
            raise ValueError("role must be member (ORG_USER) or owner (ORG_ADMIN).")

        if parsed not in SELF_REGISTERABLE_ROLES:
            raise ValueError("role must be ORG_USER (member) or ORG_ADMIN (owner).")
        return parsed


class UserLoginRequest(BaseModel):
    """Login credentials."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class UserProfile(BaseModel):
    """Authenticated user profile (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    last_login_at: Optional[datetime] = None
    organization: Optional[OrganizationPublic] = None


class TokenResponse(BaseModel):
    """JWT access token response."""

    access_token: str
    token_type: str = "bearer"
    user: UserProfile
