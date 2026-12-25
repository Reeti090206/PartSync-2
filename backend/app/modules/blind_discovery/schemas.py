from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class BlindDiscoveryPreferencesResponse(BaseModel):
    """Organization-level Blind Inventory Discovery privacy preferences."""

    model_config = ConfigDict(from_attributes=True)

    organization_id: UUID
    blind_discovery_enabled: bool
    blind_allow_exact_match: bool
    blind_allow_potential_match: bool
    blind_min_order_quantity: int
    blind_permitted_categories: List[str]
    updated_at: datetime


class BlindDiscoveryPreferencesUpdateRequest(BaseModel):
    """Partial update payload for organization Blind Inventory Discovery preferences."""

    model_config = ConfigDict(extra="forbid")

    blind_discovery_enabled: Optional[bool] = None
    blind_allow_exact_match: Optional[bool] = None
    blind_allow_potential_match: Optional[bool] = None
    blind_min_order_quantity: Optional[int] = Field(default=None, ge=1, le=1_000_000)
    blind_permitted_categories: Optional[List[str]] = Field(default=None, max_length=50)

    @field_validator("blind_permitted_categories", mode="before")
    @classmethod
    def clean_categories(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, list):
            raise ValueError("blind_permitted_categories must be a list of category names.")
        cleaned: List[str] = []
        seen: set[str] = set()
        for raw in value:
            if not isinstance(raw, str):
                raise ValueError("Each permitted category must be a string.")
            cat = " ".join(raw.strip().split())
            if not cat:
                continue
            if len(cat) > 80:
                raise ValueError("Each permitted category must be at most 80 characters.")
            key = cat.casefold()
            if key not in seen:
                seen.add(key)
                cleaned.append(cat)
        return cleaned
