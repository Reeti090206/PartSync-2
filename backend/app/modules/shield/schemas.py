from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import (
    OrgType,
    PartCondition,
    RequestUrgency,
    ShieldAvailabilityBand,
    ShieldConsentStatus,
    ShieldIntroductionStatus,
    ShieldMatchType,
    ShieldRequestStatus,
)


class ShieldRevealedContact(BaseModel):
    """Identity and contact information revealed ONLY after mutual consent."""

    organization_id: UUID
    organization_name: str
    org_type: OrgType
    city: str
    state: str
    address: str
    contact_email: str
    contact_phone: Optional[str] = None


class ShieldRequestCreate(BaseModel):
    """Private spare-part requirement submitted by a buyer factory."""

    part_number: Optional[str] = Field(default=None, max_length=120)
    part_name: str = Field(..., min_length=2, max_length=255)
    requested_quantity: int = Field(..., ge=1, le=1_000_000)
    urgency: RequestUrgency = RequestUrgency.MEDIUM
    notes: Optional[str] = Field(default=None, max_length=1000)


class ShieldBuyerMatchResponse(BaseModel):
    """Restricted buyer-facing match response: hides supplier identity, exact stock, and precise location."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    anonymous_label: str
    match_type: ShieldMatchType
    part_id: UUID
    canonical_part_number: str
    part_name: str
    category: str
    manufacturer: Optional[str] = None
    condition: PartCondition
    availability_band: ShieldAvailabilityBand
    region_label: str
    introduction_status: ShieldIntroductionStatus
    buyer_consent: ShieldConsentStatus
    supplier_consent: ShieldConsentStatus
    mutual_approval: bool
    revealed_at: Optional[datetime] = None
    revealed_contact: Optional[ShieldRevealedContact] = None


class ShieldRequestResponse(BaseModel):
    """Restricted buyer-facing Shield request with anonymous matches."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    requested_part_number: Optional[str] = None
    normalized_part_number: Optional[str] = None
    part_name: str
    requested_quantity: int
    urgency: RequestUrgency
    notes: Optional[str] = None
    status: ShieldRequestStatus
    created_at: datetime
    updated_at: datetime
    matches: List[ShieldBuyerMatchResponse] = Field(default_factory=list)


class ShieldRequestListResponse(BaseModel):
    items: List[ShieldRequestResponse]
    total: int


class ShieldSupplierRequestResponse(BaseModel):
    """Restricted supplier-facing incoming request: hides buyer identity until mutual approval."""

    match_id: UUID
    shield_request_id: UUID
    anonymous_buyer_label: str
    requested_part_number: Optional[str] = None
    requested_part_name: str
    requested_quantity: int
    urgency: RequestUrgency
    notes: Optional[str] = None
    match_type: ShieldMatchType
    availability_band: ShieldAvailabilityBand
    condition: PartCondition
    introduction_status: ShieldIntroductionStatus
    buyer_consent: ShieldConsentStatus
    supplier_consent: ShieldConsentStatus
    mutual_approval: bool
    buyer_note: Optional[str] = None
    supplier_note: Optional[str] = None
    created_at: datetime
    revealed_at: Optional[datetime] = None
    revealed_contact: Optional[ShieldRevealedContact] = None


class ShieldSupplierRequestListResponse(BaseModel):
    items: List[ShieldSupplierRequestResponse]
    total: int


class ShieldActionNoteRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


class ShieldConsentDecisionRequest(BaseModel):
    approved: bool
    note: Optional[str] = Field(default=None, max_length=500)
