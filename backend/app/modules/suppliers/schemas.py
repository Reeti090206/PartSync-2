from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.db.enums import OrgType, PartCondition, VerificationStatus
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.search.schemas import CanonicalPartSummary, SearchMatchTier


class SupplierStatistics(BaseModel):
    """Public operational summary computed strictly from verified active inventory."""

    active_verified_listings: int = 0
    total_free_units: int = 0
    distinct_verified_parts: int = 0
    last_inventory_updated_at: Optional[datetime] = None


class SupplierResponseMetrics(BaseModel):
    """Empirical RFQ/quotation response metrics derived strictly from actual procurement records."""

    rfqs_received: int = 0
    quotations_submitted: int = 0
    response_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    avg_response_hours: Optional[float] = Field(default=None, ge=0.0)


class SupplierProfilePublic(BaseModel):
    """Public verified supplier profile. Never exposes private street address or internal contacts."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    org_type: OrgType
    verification_status: VerificationStatus
    is_discoverable: bool
    public_description: Optional[str] = None
    supplier_categories: List[str] = Field(default_factory=list)
    supported_manufacturers: List[str] = Field(default_factory=list)
    city: str
    state: str
    country: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    coordinates_hidden: bool = False
    distance_km: Optional[float] = None
    public_contact_email: Optional[str] = None
    public_contact_phone: Optional[str] = None
    statistics: SupplierStatistics = Field(default_factory=SupplierStatistics)
    response_metrics: Optional[SupplierResponseMetrics] = None
    is_synthetic: bool = False


class SupplierProfileSelfResponse(SupplierProfilePublic):
    """Authenticated supplier organization's own profile & privacy settings."""

    hide_exact_coordinates: bool
    show_public_contact: bool
    actual_latitude: float
    actual_longitude: float
    updated_at: datetime


class SupplierProfileUpdateRequest(BaseModel):
    """Permitted profile and privacy updates for a supplier's own organization."""

    is_discoverable: Optional[bool] = None
    public_description: Optional[str] = Field(default=None, max_length=2000)
    supplier_categories: Optional[List[str]] = Field(default=None, max_length=25)
    supported_manufacturers: Optional[List[str]] = Field(default=None, max_length=50)
    hide_exact_coordinates: Optional[bool] = None
    show_public_contact: Optional[bool] = None
    public_contact_email: Optional[EmailStr] = None
    public_contact_phone: Optional[str] = Field(default=None, max_length=50)


class SupplierDiscoveryResponse(BaseModel):
    """Paginated response for supplier directory and nearby discovery."""

    items: List[SupplierProfilePublic]
    total: int
    page: int
    page_size: int
    total_pages: int
    applied_filters: dict = Field(default_factory=dict)


class StockDiscoveryOffer(BaseModel):
    """Public supplier inventory availability offer. Exposes free_quantity only (never reserved_quantity)."""

    supplier: SupplierProfilePublic
    part: CanonicalPartSummary
    inventory_id: UUID
    free_quantity: int = Field(ge=0)
    unit: str = "units"
    condition: PartCondition
    unit_price: Optional[Decimal] = None
    currency: Optional[str] = None
    last_verified_at: datetime
    freshness_status: str
    location_label: str
    distance_km: Optional[float] = None
    match_tier: SearchMatchTier
    compatibility_classification: CompatibilityClassification
    is_valid_alternative: bool
    requires_engineering_validation: bool
    is_fuzzy_match: bool = False
    compatibility_note: str
    is_own_organization: bool = False
    ranking_explanation: Optional["SupplierRankingBreakdown"] = None
    other_matching_listings_count: int = 0


class SupplierRankSignal(BaseModel):
    """Single explainable signal contributing to supplier discovery ranking."""

    signal: str
    raw_value: float
    weight: float
    contribution: float
    available: bool = True
    detail: str


class SupplierSeparatedDimensions(BaseModel):
    """Separated ranking dimensions so relevance never masks compatibility, distance, or price."""

    supplier_relevance_score: float
    compatibility_classification: CompatibilityClassification
    is_valid_alternative: bool
    requires_engineering_validation: bool
    free_quantity: int
    distance_km: Optional[float] = None
    unit_price: Optional[Decimal] = None
    currency: Optional[str] = None
    freshness_status: str
    verified_supplier: bool
    response_rate: Optional[float] = None


class SupplierRankingBreakdown(BaseModel):
    """Machine-readable supplier recommendation explanation (NOT a probability)."""

    final_score: float
    is_probability: bool = False
    score_note: str = (
        "Deterministic multi-factor recommendation index; NOT a probability of technical interchangeability."
    )
    dimensions: SupplierSeparatedDimensions
    signals: List[SupplierRankSignal] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class SupplierRankingConfig(BaseModel):
    """Configurable weights for explainable supplier discovery ranking."""

    exact_match_weight: float = Field(default=0.28, ge=0.0)
    compatibility_weight: float = Field(default=0.20, ge=0.0)
    availability_weight: float = Field(default=0.18, ge=0.0)
    distance_weight: float = Field(default=0.14, ge=0.0)
    freshness_weight: float = Field(default=0.08, ge=0.0)
    price_weight: float = Field(default=0.06, ge=0.0)
    verification_weight: float = Field(default=0.04, ge=0.0)
    response_history_weight: float = Field(default=0.02, ge=0.0)
    distance_scale_km: float = Field(default=100.0, gt=0.0)
    freshness_full_days: float = Field(default=7.0, gt=0.0)
    freshness_stale_days: float = Field(default=90.0, gt=0.0)


class StockDiscoveryRequest(BaseModel):
    """Request payload for integrated part search + supplier stock discovery."""

    model_config = ConfigDict(extra="forbid")

    query: Optional[str] = Field(default=None, max_length=300)
    manufacturer: Optional[str] = Field(default=None, max_length=120)
    category: Optional[str] = Field(default=None, max_length=100)
    target_part_id: Optional[UUID] = None
    target_specs: Optional[Dict[str, Any]] = None
    min_quantity: int = Field(default=1, ge=1, le=1000000)
    condition: Optional[PartCondition] = None
    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lon: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    radius_km: Optional[float] = Field(default=None, gt=0.0, le=20000.0)
    use_my_location: bool = True
    city: Optional[str] = Field(default=None, max_length=100)
    exact_only: bool = False
    exclude_incompatible: bool = True
    include_own_organization: bool = False
    deduplicate_by_supplier: bool = False
    sort_by: str = Field(default="recommended", pattern="^(recommended|relevance|distance|quantity|price)$")
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=100)


class StockDiscoveryResponse(BaseModel):
    """Paginated response of verified supplier stock offers matching searched parts."""

    query_original: Optional[str] = None
    query_normalized: Optional[str] = None
    exact_match_found: bool = False
    items: List[StockDiscoveryOffer]
    total: int
    page: int
    page_size: int
    total_pages: int
    applied_filters: dict = Field(default_factory=dict)


StockDiscoveryOffer.model_rebuild()
