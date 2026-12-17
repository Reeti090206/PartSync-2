from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.db.enums import OrgType, VerificationStatus

PUBLIC_REGISTERABLE_ORG_TYPES = {
    OrgType.FACTORY,
    OrgType.SUPPLIER,
    OrgType.REPAIR_SHOP,
}


class OrganizationCreate(BaseModel):
    """Request schema for registering a Factory, Supplier, or Repair Shop."""

    name: str = Field(..., min_length=2, max_length=200)
    org_type: OrgType
    address: str = Field(..., min_length=3, max_length=1000)
    city: str = Field(..., min_length=2, max_length=100)
    state: str = Field(..., min_length=2, max_length=100)
    country: str = Field(default="India", min_length=2, max_length=100)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    contact_email: EmailStr
    contact_phone: Optional[str] = Field(default=None, max_length=50)
    is_synthetic: bool = False

    @field_validator("org_type", mode="before")
    @classmethod
    def normalize_and_validate_org_type(cls, value: object) -> OrgType:
        if isinstance(value, str):
            normalized = value.strip().upper()
            try:
                parsed = OrgType(normalized)
            except ValueError as exc:
                raise ValueError("org_type must be one of: factory, supplier, repair_shop.") from exc
        elif isinstance(value, OrgType):
            parsed = value
        else:
            raise ValueError("org_type must be one of: factory, supplier, repair_shop.")

        if parsed not in PUBLIC_REGISTERABLE_ORG_TYPES:
            raise ValueError("Only factory, supplier, or repair_shop can be registered.")
        return parsed

    @field_validator("name", "address", "city", "state", "country", mode="before")
    @classmethod
    def strip_required_strings(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("Field cannot be blank.")
            return stripped
        return value


class OrganizationUpdate(BaseModel):
    """Partial update schema for organization details."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    address: Optional[str] = Field(default=None, min_length=3, max_length=1000)
    city: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state: Optional[str] = Field(default=None, min_length=2, max_length=100)
    country: Optional[str] = Field(default=None, min_length=2, max_length=100)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    contact_email: Optional[EmailStr] = None
    contact_phone: Optional[str] = Field(default=None, max_length=50)


class OrganizationVerifyRequest(BaseModel):
    """Administrator request to update an organization's verification status."""

    new_status: VerificationStatus
    reason: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("new_status")
    @classmethod
    def validate_target_status(cls, value: VerificationStatus) -> VerificationStatus:
        if value not in {
            VerificationStatus.VERIFIED,
            VerificationStatus.REJECTED,
            VerificationStatus.SUSPENDED,
        }:
            raise ValueError("new_status must be VERIFIED, REJECTED, or SUSPENDED.")
        return value


class OrganizationPublic(BaseModel):
    """Public organization summary (excludes private contact_email, contact_phone, and street address)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    org_type: OrgType
    verification_status: VerificationStatus
    city: str
    state: str
    country: str
    latitude: float
    longitude: float
    is_synthetic: bool


class OrganizationDetail(OrganizationPublic):
    """Private/authenticated organization detail including address and contact information."""

    address: str
    postal_code: Optional[str] = None
    contact_email: EmailStr
    contact_phone: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class VerificationLogResponse(BaseModel):
    """Audit log entry for organization verification changes."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    admin_user_id: UUID
    previous_status: VerificationStatus
    new_status: VerificationStatus
    reason: Optional[str] = None
    created_at: datetime
