from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import InventoryVerificationStatus, PartCondition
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


class PartSearchItem(BaseModel):
    """Single deduplicated canonical part entry in hybrid search results."""

    part: CanonicalPartSummary
    match_tier: SearchMatchTier
    priority_rank: int
    relevance_score: float
    text_signals: TextMatchSignal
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
