from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.enums import InventoryVerificationStatus, PartCondition
from app.modules.compatibility.schemas import CompatibilityClassification, CompatibilityResult
from app.modules.organizations.schemas import OrganizationPublic


class ExactMatchType(str, Enum):
    """Classification of how an identifier matched a canonical part."""

    CANONICAL_PART_NUMBER = "CANONICAL_PART_NUMBER"
    REGISTERED_ALIAS = "REGISTERED_ALIAS"
    MANUFACTURER_QUALIFIED = "MANUFACTURER_QUALIFIED"
    AMBIGUOUS = "AMBIGUOUS"
    NONE = "NONE"


class SearchMatchTier(str, Enum):
    """Ordered priority tier for hybrid part search (Checkpoint 4.4)."""

    CANONICAL_PART_NUMBER = "CANONICAL_PART_NUMBER"
    REGISTERED_ALIAS = "REGISTERED_ALIAS"
    MANUFACTURER_QUALIFIED = "MANUFACTURER_QUALIFIED"
    FULL_TEXT = "FULL_TEXT"
    FUZZY = "FUZZY"


class SearchConfig(BaseModel):
    """Configurable thresholds and candidate limits for FTS and fuzzy search."""

    enable_fts: bool = True
    enable_fuzzy: bool = True
    trigram_threshold: float = Field(default=0.25, ge=0.05, le=1.0)
    word_similarity_threshold: float = Field(default=0.45, ge=0.1, le=1.0)
    min_fuzzy_score: float = Field(default=0.25, ge=0.05, le=1.0)
    max_fts_candidates: int = Field(default=200, ge=1, le=1000)
    max_fuzzy_candidates: int = Field(default=200, ge=1, le=1000)
    fts_weight: float = Field(default=0.6, ge=0.0)
    name_similarity_weight: float = Field(default=0.35, ge=0.0)
    part_number_similarity_weight: float = Field(default=0.30, ge=0.0)
    manufacturer_weight: float = Field(default=0.20, ge=0.0)
    alias_weight: float = Field(default=0.20, ge=0.0)
    description_weight: float = Field(default=0.15, ge=0.0)


class CanonicalPartSummary(BaseModel):
    """Canonical part metadata returned in search results."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    canonical_part_number: str
    name: str
    category: str
    manufacturer: Optional[str] = None
    description: Optional[str] = None
    specs: Dict[str, Any]
    aliases: List[str]
    is_synthetic: bool


class MatchedInventoryListing(BaseModel):
    """Verified, organization-safe inventory listing for a matched canonical part."""

    inventory_id: UUID
    organization: OrganizationPublic
    part_id: UUID
    original_part_number: Optional[str] = None
    original_name: str
    condition: PartCondition
    available_quantity: int
    reserved_quantity: int
    free_quantity: int
    unit_price: Optional[Decimal] = None
    currency: str
    verification_status: InventoryVerificationStatus
    last_verified_at: datetime
    is_synthetic: bool
    is_own_organization: bool = False


class ExactMatchCandidate(BaseModel):
    """A single canonical part matched via exact identifier rules, plus visible stock."""

    part: CanonicalPartSummary
    match_type: ExactMatchType
    matched_value: str
    normalized_matched_value: str
    explanation: str
    inventory_listings: List[MatchedInventoryListing]
    total_free_quantity: int


class ExactPartSearchResult(BaseModel):
    """Explainable result envelope for exact part-number matching."""

    query_original: Optional[str] = None
    query_normalized: Optional[str] = None
    manufacturer_filter_normalized: Optional[str] = None
    match_type: ExactMatchType
    is_ambiguous: bool = False
    explanation: str
    matches: List[ExactMatchCandidate]


class TextMatchSignal(BaseModel):
    """Diagnostic breakdown of FTS and trigram similarity signals (not interchangeability)."""

    fts_rank: float = 0.0
    name_similarity: float = 0.0
    part_number_similarity: float = 0.0
    manufacturer_similarity: float = 0.0
    description_similarity: float = 0.0
    alias_similarity: float = 0.0
    matched_fields: List[str] = Field(default_factory=list)


class RankingConfig(BaseModel):
    """Configurable weighted signals for explainable multi-factor ranking.

    Relevance scores produced with this configuration are deterministic weighted ranking
    indicators, NOT probabilities of technical interchangeability.
    """

    exact_match_weight: float = Field(default=0.35, ge=0.0)
    canonical_exact_factor: float = Field(default=1.00, ge=0.0, le=1.0)
    alias_exact_factor: float = Field(default=0.90, ge=0.0, le=1.0)
    manufacturer_qualified_exact_factor: float = Field(default=0.85, ge=0.0, le=1.0)
    full_text_weight: float = Field(default=0.20, ge=0.0)
    fuzzy_similarity_weight: float = Field(default=0.14, ge=0.0)
    technical_attribute_weight: float = Field(default=0.15, ge=0.0)
    compatibility_weight: float = Field(default=0.12, ge=0.0)
    manufacturer_match_weight: float = Field(default=0.06, ge=0.0)
    inventory_availability_weight: float = Field(default=0.07, ge=0.0)
    inventory_freshness_weight: float = Field(default=0.05, ge=0.0)
    incompatible_penalty: float = Field(default=0.40, ge=0.0)
    availability_saturation_qty: int = Field(default=20, ge=1)
    freshness_full_days: float = Field(default=7.0, ge=0.1)
    freshness_stale_days: float = Field(default=90.0, ge=1.0)


class RankSignalContribution(BaseModel):
    """Single signal's normalized input, weight, and contribution to ranking."""

    signal: str
    raw_value: float
    weight: float
    contribution: float
    matched: bool
    detail: str


class StockAvailabilitySummary(BaseModel):
    """Separated stock dimension summarizing visible verified inventory only."""

    total_free_quantity: int
    listing_count: int
    in_stock: bool
    most_recent_verified_at: Optional[datetime] = None
    freshness_status: str


class SeparatedSearchDimensions(BaseModel):
    """Explicit separation of independent evaluation dimensions (never collapsed into one number)."""

    search_relevance: float
    technical_compatibility: CompatibilityClassification
    is_valid_alternative: bool
    requires_engineering_validation: bool
    stock_availability: StockAvailabilitySummary
    distance_km: Optional[float] = None
    unit_price: Optional[Decimal] = None
    currency: Optional[str] = None
    delivery_estimate: Optional[str] = None


class SearchRankingBreakdown(BaseModel):
    """Machine-readable ranking explanation attached to each search result."""

    final_score: float
    is_probability: bool = False
    score_note: str = (
        "Weighted relevance ranking metric only; NOT a probability of technical interchangeability."
    )
    priority_tier: SearchMatchTier
    priority_rank: int
    compatibility_classification: CompatibilityClassification
    is_valid_alternative: bool
    requires_engineering_validation: bool
    signals: List[RankSignalContribution] = Field(default_factory=list)
    matching_signals: List[str] = Field(default_factory=list)
    negative_signals: List[str] = Field(default_factory=list)
    missing_specifications: List[str] = Field(default_factory=list)
    inventory_availability_contribution: float = 0.0
    inventory_freshness_contribution: float = 0.0
    ranking_reasons: List[str] = Field(default_factory=list)


class PartSearchItem(BaseModel):
    """Single deduplicated canonical part entry in hybrid search results."""

    part: CanonicalPartSummary
    match_tier: SearchMatchTier
    priority_rank: int
    relevance_score: float
    text_signals: TextMatchSignal
    compatibility_classification: CompatibilityClassification
    is_valid_alternative: bool
    requires_engineering_validation: bool
    ranking_explanation: SearchRankingBreakdown
    dimensions: SeparatedSearchDimensions
    explanation: str
    inventory_listings: List[MatchedInventoryListing]
    total_free_quantity: int


class PartSearchResponse(BaseModel):
    """Paginated hybrid search response preserving exact > FTS > fuzzy priority."""

    query_original: Optional[str] = None
    query_normalized: Optional[str] = None
    manufacturer_filter_normalized: Optional[str] = None
    category_filter: Optional[str] = None
    exact_match_found: bool = False
    dialect_used: str
    items: List[PartSearchItem]
    total: int
    page: int
    page_size: int


class PartSearchRequest(BaseModel):
    """Validated JSON request body for authenticated hybrid part search."""

    model_config = ConfigDict(extra="forbid")

    query: Optional[str] = Field(default=None, max_length=300)
    manufacturer: Optional[str] = Field(default=None, max_length=120)
    category: Optional[str] = Field(default=None, max_length=100)
    in_stock_only: bool = False
    exclude_incompatible: bool = False
    target_part_id: Optional[UUID] = None
    target_specs: Optional[Dict[str, Any]] = None
    page: int = Field(default=1, ge=1, le=1000)
    page_size: int = Field(default=20, ge=1, le=100)

    @field_validator("target_specs")
    @classmethod
    def _validate_target_specs(
        cls, value: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        if value is None:
            return None
        if len(value) > 30:
            raise ValueError("target_specs cannot contain more than 30 attributes.")
        for key, item in value.items():
            if not isinstance(key, str) or not key.strip() or len(key) > 64:
                raise ValueError("target_specs keys must be non-empty strings up to 64 chars.")
            if item is not None and not isinstance(item, (str, int, float, bool)):
                raise ValueError(f"target_specs['{key}'] must be a scalar JSON value.")
            if not isinstance(item, bool) and isinstance(item, (int, float)) and item < 0:
                raise ValueError(f"target_specs['{key}'] must not be negative.")
        return value

    @model_validator(mode="after")
    def _check_exclusive_target(self) -> "PartSearchRequest":
        if self.target_part_id is not None and self.target_specs is not None:
            raise ValueError("Provide either target_part_id or target_specs, not both.")
        return self


class PartCompareRequest(BaseModel):
    """Request body for comparing a target canonical part against candidate parts."""

    model_config = ConfigDict(extra="forbid")

    target_part_id: UUID
    candidate_part_ids: List[UUID] = Field(min_length=1, max_length=25)


class PartComparisonItem(BaseModel):
    """Compatibility assessment for a single candidate part relative to target."""

    candidate_part: CanonicalPartSummary
    compatibility: CompatibilityResult


class PartCompareResponse(BaseModel):
    """Structured multi-candidate compatibility comparison response."""

    target_part: CanonicalPartSummary
    comparisons: List[PartComparisonItem]
