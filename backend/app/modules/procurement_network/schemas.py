from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.enums import (
    PartCondition,
    PurchaseOrderStatus,
    QuotationStatus,
    RFQStatus,
    RFQTargetStatus,
    RequestUrgency,
)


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


class QuotationSubmitRequest(BaseModel):
    """Create or revise a supplier quotation for an active targeted RFQ."""

    model_config = ConfigDict(extra="forbid")

    part_id: Optional[UUID] = None
    source_inventory_id: Optional[UUID] = None
    compatibility_classification: Optional[str] = Field(default=None, max_length=40)
    unit_price: Decimal = Field(gt=0, decimal_places=2, max_digits=12)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    offered_quantity: int = Field(gt=0, le=1000000)
    lead_time_days: int = Field(default=1, ge=0, le=3650)
    condition: PartCondition = PartCondition.NEW
    warranty_terms: Optional[str] = Field(default=None, max_length=500)
    notes: Optional[str] = Field(default=None, max_length=3000)
    valid_until: datetime

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("currency must be a 3-letter ISO currency code (e.g. INR, USD, EUR).")
        return cleaned


class QuotationVersionResponse(BaseModel):
    """Immutable historical snapshot of a quotation version."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    quotation_id: UUID
    version_number: int
    submitted_by_user_id: UUID
    compatibility_classification: str
    unit_price: Decimal
    currency: str
    offered_quantity: int
    lead_time_days: int
    condition: PartCondition
    warranty_terms: Optional[str] = None
    notes: Optional[str] = None
    valid_until: datetime
    created_at: datetime


class QuotationResponse(BaseModel):
    """Supplier quotation view including immutable version history and expiry flag."""

    id: UUID
    quotation_number: str
    rfq_id: UUID
    rfq_number: str
    rfq_target_id: UUID
    buyer_organization_id: UUID
    supplier_organization_id: UUID
    supplier_name: str
    supplier_city: Optional[str] = None
    submitted_by_user_id: UUID
    part_id: Optional[UUID] = None
    source_inventory_id: Optional[UUID] = None
    compatibility_classification: str
    unit_price: Decimal
    currency: str
    offered_quantity: int
    total_price: Decimal
    lead_time_days: int
    condition: PartCondition
    warranty_terms: Optional[str] = None
    notes: Optional[str] = None
    valid_until: datetime
    is_expired: bool
    status: QuotationStatus
    current_version: int
    created_at: datetime
    updated_at: datetime
    versions: List[QuotationVersionResponse] = Field(default_factory=list)


class QuotationListResponse(BaseModel):
    """Paginated quotations list."""

    items: List[QuotationResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class QuoteComparisonItem(BaseModel):
    """Single supplier quotation enriched with comparison metrics and safety warnings."""

    quotation: QuotationResponse
    meets_required_quantity: bool
    distance_km: Optional[float] = None
    is_compatible_exact: bool
    is_incompatible: bool
    requires_engineering_validation: bool
    is_eligible_for_selection: bool
    ineligible_reason: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    highlights: List[str] = Field(default_factory=list)


class QuoteComparisonResponse(BaseModel):
    """Side-by-side RFQ quotation comparison without mixing currencies or inventing FX rates."""

    rfq_id: UUID
    rfq_number: str
    required_quantity: int
    unit: str
    currencies_present: List[str] = Field(default_factory=list)
    currency_mismatch: bool = False
    currency_note: Optional[str] = None
    lowest_unit_price_by_currency: Dict[str, UUID] = Field(default_factory=dict)
    lowest_total_price_by_currency: Dict[str, UUID] = Field(default_factory=dict)
    fastest_lead_time_quotation_id: Optional[UUID] = None
    recommended_quotation_id: Optional[UUID] = None
    recommendation_summary: str
    items: List[QuoteComparisonItem] = Field(default_factory=list)


class SelectQuotationRequest(BaseModel):
    """Buyer request to accept one winning quotation for an RFQ."""

    model_config = ConfigDict(extra="forbid")

    quotation_id: UUID
    selection_note: Optional[str] = Field(default=None, max_length=1000)
    engineering_validation_confirmed: bool = True


class SelectQuotationResponse(BaseModel):
    """Outcome of buyer selecting a winning quotation."""

    rfq: RFQResponse
    selected_quotation: QuotationResponse
    rejected_quotation_ids: List[UUID] = Field(default_factory=list)


class PurchaseOrderCreateRequest(BaseModel):
    """Create a Purchase Order from an accepted/valid quotation or direct supplier offer."""

    model_config = ConfigDict(extra="forbid")

    quotation_id: Optional[UUID] = None
    supplier_organization_id: Optional[UUID] = None
    part_id: Optional[UUID] = None
    part_number_snapshot: Optional[str] = Field(default=None, max_length=120)
    part_name_snapshot: Optional[str] = Field(default=None, max_length=255)
    quantity: Optional[int] = Field(default=None, gt=0, le=1000000)
    unit: str = Field(default="units", min_length=1, max_length=30)
    unit_price: Optional[Decimal] = Field(default=None, gt=0, decimal_places=2, max_digits=12)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    condition: PartCondition = PartCondition.NEW
    delivery_city: Optional[str] = Field(default=None, max_length=100)
    delivery_state: Optional[str] = Field(default=None, max_length=100)
    delivery_country: Optional[str] = Field(default=None, max_length=100)
    delivery_address: Optional[str] = Field(default=None, max_length=1000)
    notes: Optional[str] = Field(default=None, max_length=3000)
    submit_immediately: bool = True
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=120)

    @model_validator(mode="after")
    def _validate_source(self) -> "PurchaseOrderCreateRequest":
        if self.quotation_id is None:
            if self.supplier_organization_id is None:
                raise ValueError("Provide either quotation_id or supplier_organization_id.")
            if self.part_id is None and not (self.part_name_snapshot and self.part_name_snapshot.strip()):
                raise ValueError("Provide part_id or part_name_snapshot for direct POs.")
            if self.quantity is None or self.unit_price is None:
                raise ValueError("quantity and unit_price are required for direct POs.")
        return self


class PurchaseOrderTransitionRequest(BaseModel):
    """Controlled lifecycle transition for a Purchase Order."""

    model_config = ConfigDict(extra="forbid")

    target_status: PurchaseOrderStatus
    reason: Optional[str] = Field(default=None, max_length=1000)
    carrier_name: Optional[str] = Field(default=None, max_length=120)
    shipping_reference: Optional[str] = Field(default=None, max_length=120)
    expected_delivery_date: Optional[datetime] = None


class PurchaseOrderResponse(BaseModel):
    """Full Purchase Order detail including lifecycle timestamps and immutable audit trail."""

    id: UUID
    order_number: str
    buyer_organization_id: UUID
    buyer_organization_name: str
    supplier_organization_id: UUID
    supplier_organization_name: str
    created_by_user_id: UUID
    rfq_id: Optional[UUID] = None
    quotation_id: Optional[UUID] = None
    part_id: Optional[UUID] = None
    part_number_snapshot: Optional[str] = None
    part_name_snapshot: str
    quantity: int
    unit: str
    unit_price: Decimal
    total_amount: Decimal
    currency: str
    condition: PartCondition
    delivery_city: Optional[str] = None
    delivery_state: Optional[str] = None
    delivery_country: Optional[str] = None
    delivery_address: Optional[str] = None
    notes: Optional[str] = None
    carrier_name: Optional[str] = None
    shipping_reference: Optional[str] = None
    expected_delivery_date: Optional[datetime] = None
    status: PurchaseOrderStatus
    submitted_at: Optional[datetime] = None
    acknowledged_at: Optional[datetime] = None
    shipped_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    rejected_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    events: List[ProcurementEventResponse] = Field(default_factory=list)


class PurchaseOrderListResponse(BaseModel):
    """Paginated Purchase Orders list."""

    items: List[PurchaseOrderResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
