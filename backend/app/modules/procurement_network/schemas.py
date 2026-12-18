from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.enums import RFQStatus, RFQTargetStatus, RequestUrgency


class RFQTargetInput(BaseModel):
    """Target verified supplier organization (and optional source inventory listing)."""

    supplier_organization_id: UUID
    source_inventory_id: Optional[UUID] = None


class RFQCreateRequest(BaseModel):
    """Create a Draft or immediately Sent RFQ targeting one or more verified suppliers."""

    model_config = ConfigDict(extra="forbid")

    part_id: Optional[UUID] = None
    requested_part_number: Optional[str] = Field(default=None, max_length=120)
    requested_part_name: Optional[str] = Field(default=None, max_length=255)
    requested_manufacturer: Optional[str] = Field(default=None, max_length=120)
    required_quantity: int = Field(gt=0, le=1000000)
    unit: str = Field(default="units", min_length=1, max_length=30)
    required_delivery_date: Optional[datetime] = None
    delivery_city: Optional[str] = Field(default=None, max_length=100)
    delivery_state: Optional[str] = Field(default=None, max_length=100)
    delivery_country: Optional[str] = Field(default=None, max_length=100)
    technical_notes: Optional[str] = Field(default=None, max_length=3000)
    urgency: RequestUrgency = RequestUrgency.MEDIUM
    expires_at: Optional[datetime] = None
    targets: List[RFQTargetInput] = Field(min_length=1, max_length=25)
    send_immediately: bool = False
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=120)

    @model_validator(mode="after")
    def _validate_part_or_name(self) -> "RFQCreateRequest":
        if self.part_id is None and not (self.requested_part_name and self.requested_part_name.strip()):
            raise ValueError("Provide either part_id or requested_part_name.")
        seen: set[UUID] = set()
        for t in self.targets:
            if t.supplier_organization_id in seen:
                raise ValueError("Duplicate supplier_organization_id in RFQ targets.")
            seen.add(t.supplier_organization_id)
        return self


class RFQActionNoteRequest(BaseModel):
    """Optional note/reason supplied with an RFQ cancel, close, or supplier decline action."""

    reason: Optional[str] = Field(default=None, max_length=1000)


class RFQTargetResponse(BaseModel):
    """Target supplier summary inside an RFQ response (no private org address leaked)."""

    id: UUID
    supplier_organization_id: UUID
    supplier_name: str
    supplier_city: Optional[str] = None
    supplier_state: Optional[str] = None
    source_inventory_id: Optional[UUID] = None
    target_status: RFQTargetStatus
    invited_at: Optional[datetime] = None
    responded_at: Optional[datetime] = None
    supplier_notes: Optional[str] = None


class ProcurementEventResponse(BaseModel):
    """Immutable audit log item."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    entity_type: str
    entity_id: UUID
    organization_id: Optional[UUID] = None
    actor_user_id: Optional[UUID] = None
    event_type: str
    previous_status: Optional[str] = None
    new_status: Optional[str] = None
    summary: str
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RFQResponse(BaseModel):
    """Full buyer or targeted-supplier view of an RFQ."""

    id: UUID
    rfq_number: str
    buyer_organization_id: UUID
    buyer_organization_name: str
    created_by_user_id: UUID
    part_id: Optional[UUID] = None
    requested_part_number: Optional[str] = None
    requested_part_name: str
    requested_manufacturer: Optional[str] = None
    required_quantity: int
    unit: str
    required_delivery_date: Optional[datetime] = None
    delivery_city: Optional[str] = None
    delivery_state: Optional[str] = None
    delivery_country: Optional[str] = None
    technical_notes: Optional[str] = None
    urgency: RequestUrgency
    status: RFQStatus
    expires_at: Optional[datetime] = None
    sent_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    selected_quotation_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime
    targets: List[RFQTargetResponse] = Field(default_factory=list)
    events: List[ProcurementEventResponse] = Field(default_factory=list)


class RFQListResponse(BaseModel):
    """Paginated RFQ listing."""

    items: List[RFQResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
