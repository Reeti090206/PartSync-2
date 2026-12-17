from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.enums import InventoryVerificationStatus, PartCondition


class InventoryCreateRequest(BaseModel):
    """Manual inventory creation referencing an existing canonical part."""

    part_id: UUID
    original_name: str = Field(..., min_length=2, max_length=500)
    original_part_number: Optional[str] = Field(default=None, max_length=120)
    condition: PartCondition = PartCondition.NEW
    available_quantity: int = Field(..., ge=0)
    reserved_quantity: int = Field(default=0, ge=0)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    warehouse_location: Optional[str] = Field(default=None, max_length=120)
    is_synthetic: bool = False

    @field_validator("original_name", mode="before")
    @classmethod
    def strip_original_name(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("original_name cannot be blank.")
            return stripped
        return value

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @model_validator(mode="after")
    def validate_reserved_lte_available(self) -> "InventoryCreateRequest":
        if self.reserved_quantity > self.available_quantity:
            raise ValueError("reserved_quantity cannot exceed available_quantity.")
        return self


class InventoryUpdateRequest(BaseModel):
    """Update stock quantities, price, condition, or verification freshness (preserves original_name)."""

    available_quantity: Optional[int] = Field(default=None, ge=0)
    reserved_quantity: Optional[int] = Field(default=None, ge=0)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    condition: Optional[PartCondition] = None
    warehouse_location: Optional[str] = Field(default=None, max_length=120)
    refresh_verification: bool = False

    @field_validator("currency", mode="before")
    @classmethod
    def normalize_currency(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().upper()
        return value


class InventoryVerifyRequest(BaseModel):
    """Verify or flag an inventory listing and update last_verified_at."""

    verification_status: InventoryVerificationStatus = InventoryVerificationStatus.VERIFIED
    available_quantity: Optional[int] = Field(default=None, ge=0)
    reason: Optional[str] = Field(default=None, max_length=500)


class InventoryItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    part_id: UUID
    original_part_number: Optional[str] = None
    original_name: str
    condition: PartCondition
    available_quantity: int
    reserved_quantity: int
    free_quantity: int
    unit_price: Optional[Decimal] = None
    currency: str
    warehouse_location: Optional[str] = None
    verification_status: InventoryVerificationStatus
    last_verified_at: datetime
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime
