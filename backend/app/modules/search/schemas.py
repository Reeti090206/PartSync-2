from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.db.enums import InventoryVerificationStatus, PartCondition
from app.modules.organizations.schemas import OrganizationPublic


class ExactMatchType(str, Enum):
    """Classification of how an identifier matched a canonical part."""

    CANONICAL_PART_NUMBER = "CANONICAL_PART_NUMBER"
    REGISTERED_ALIAS = "REGISTERED_ALIAS"
    MANUFACTURER_QUALIFIED = "MANUFACTURER_QUALIFIED"
    AMBIGUOUS = "AMBIGUOUS"
    NONE = "NONE"


class CanonicalPartSummary(BaseModel):
    """Canonical part metadata returned in exact match results."""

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
