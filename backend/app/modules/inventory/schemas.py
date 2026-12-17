from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import InventoryVerificationStatus, PartCondition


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
    unit_price: Optional[Decimal] = None
    currency: str
    warehouse_location: Optional[str] = None
    verification_status: InventoryVerificationStatus
    last_verified_at: datetime
    is_synthetic: bool


class InventoryUpdateRequest(BaseModel):
    available_quantity: Optional[int] = Field(default=None, ge=0)
    unit_price: Optional[Decimal] = Field(default=None, ge=0)
    warehouse_location: Optional[str] = Field(default=None, max_length=120)
