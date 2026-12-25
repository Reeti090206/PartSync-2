from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.enums import PartCondition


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


# --- Step 2: Anonymous Inventory Discovery ---

class BlindSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=200)
    required_quantity: int = Field(default=1, ge=1, le=1_000_000)
    category: Optional[str] = Field(default=None, max_length=100)
    manufacturer: Optional[str] = Field(default=None, max_length=120)


class BlindSearchResultItem(BaseModel):
    """Strictly anonymized inventory discovery result (no org ID/name, SKU, exact qty, coords, or contact)."""

    anon_supplier_ref: str
    part_id: UUID
    canonical_part_number: str
    part_name: str
    manufacturer: Optional[str] = None
    category: Optional[str] = None
    specs: Dict[str, Any] = Field(default_factory=dict)
    match_type: str
    compatibility_classification: str
    requires_engineering_validation: bool
    condition: PartCondition
    availability_band: str  # "HIGH" | "MEDIUM" | "LOW"
    distance_band: str  # "< 10 km" | "10-25 km" | "25-50 km" | "50+ km" | "Unknown"


class BlindSearchResponse(BaseModel):
    query: str
    required_quantity: int
    total: int
    items: List[BlindSearchResultItem]


# --- Step 3: Anonymous Procurement Request & Offers ---

class BlindRequestCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anon_supplier_ref: str = Field(..., min_length=4, max_length=24)
    required_quantity: int = Field(..., ge=1, le=1_000_000)
    delivery_requirements: Optional[str] = Field(default=None, max_length=1000)


class BlindRequestDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(..., pattern="^(ACCEPT|REJECT)$")


class BlindOfferCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offered_quantity: int = Field(..., ge=1, le=1_000_000)
    unit_price: Decimal = Field(..., ge=0, decimal_places=2, max_digits=12)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    condition: PartCondition = PartCondition.NEW
    delivery_estimate: str = Field(default="2-3 business days", min_length=2, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, v: str) -> str:
        return v.strip().upper()


class BlindOfferResponse(BaseModel):
    id: UUID
    offered_quantity: int
    unit_price: Decimal
    currency: str
    condition: PartCondition
    delivery_estimate: str
    notes: Optional[str] = None
    status: str
    created_at: datetime


class DisclosedOrganizationInfo(BaseModel):
    """Revealed ONLY after both buyer and supplier approve identity disclosure."""

    organization_id: UUID
    name: str
    org_type: str
    city: str
    state: str
    country: str
    contact_email: str
    contact_phone: Optional[str] = None


class BlindRequestResponse(BaseModel):
    """Role-scoped view of a blind request: masks counterparty identity until mutual disclosure."""

    id: UUID
    request_number: str
    role: str  # "BUYER" | "SUPPLIER"
    anon_buyer_ref: str
    anon_supplier_ref: str
    part_id: UUID
    requested_part_number: str
    requested_part_name: str
    required_quantity: int
    specifications: Dict[str, Any] = Field(default_factory=dict)
    delivery_requirements: Optional[str] = None
    status: str
    disclosure_status: str  # "HIDDEN" | "PENDING" | "DISCLOSED" | "REJECTED"
    disclosure_requested_by: Optional[str] = None
    buyer_disclosure_approved: bool
    supplier_disclosure_approved: bool
    disclosed_at: Optional[datetime] = None
    disclosed_partner: Optional[DisclosedOrganizationInfo] = None
    accepted_offer_id: Optional[UUID] = None
    purchase_order_id: Optional[UUID] = None
    offers: List[BlindOfferResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class BlindRequestListResponse(BaseModel):
    items: List[BlindRequestResponse]
    total: int


class AcceptOfferResponse(BaseModel):
    request: BlindRequestResponse
    offer: BlindOfferResponse
    purchase_order_id: UUID
    po_number: str
    reserved_quantity: int
