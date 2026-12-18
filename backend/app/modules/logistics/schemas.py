from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.enums import (
    DeliveryExceptionStatus,
    DeliveryExceptionType,
    FulfilmentStatus,
    InventoryMovementType,
    PartCondition,
    PurchaseOrderStatus,
    ShipmentMilestoneCode,
    ShipmentStatus,
)


class PurchaseOrderItemResponse(BaseModel):
    """Normalized line-level fulfilment breakdown for a Purchase Order."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    purchase_order_id: UUID
    line_number: int
    part_id: Optional[UUID] = None
    source_inventory_id: Optional[UUID] = None
    part_number_snapshot: Optional[str] = None
    part_name_snapshot: str
    ordered_quantity: int
    allocated_quantity: int
    shipped_quantity: int
    delivered_quantity: int
    cancelled_quantity: int
    returned_quantity: int
    outstanding_quantity: int
    unit: str
    unit_price: Decimal
    condition: PartCondition


class ShipmentItemInput(BaseModel):
    """Line allocation requested when creating a Shipment."""

    model_config = ConfigDict(extra="forbid")

    purchase_order_item_id: Optional[UUID] = None
    quantity: int = Field(gt=0, le=1000000)


class ShipmentCreateRequest(BaseModel):
    """Supplier request to create (and optionally dispatch) a Shipment against an eligible PO."""

    model_config = ConfigDict(extra="forbid")

    purchase_order_id: UUID
    items: List[ShipmentItemInput] = Field(min_length=1, max_length=50)
    carrier_code: str = Field(default="INTERNAL", min_length=2, max_length=40)
    carrier_name: Optional[str] = Field(default=None, max_length=120)
    carrier_tracking_number: Optional[str] = Field(default=None, max_length=120)
    carrier_metadata: Dict[str, Any] = Field(default_factory=dict)
    estimated_delivery_date: Optional[datetime] = None
    notes: Optional[str] = Field(default=None, max_length=2000)
    dispatch_immediately: bool = False
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=120)

    @model_validator(mode="after")
    def _no_duplicate_po_items(self) -> "ShipmentCreateRequest":
        seen: set[Optional[UUID]] = set()
        for item in self.items:
            if item.purchase_order_item_id is not None:
                if item.purchase_order_item_id in seen:
                    raise ValueError("Duplicate purchase_order_item_id in shipment items.")
                seen.add(item.purchase_order_item_id)
        return self


class CarrierAdapterInfoResponse(BaseModel):
    """Registered carrier tracking adapter summary (no credentials exposed)."""

    carrier_code: str
    display_name: str
    supports_live_api: bool
    mode: str


class ManualTrackingUpdateRequest(BaseModel):
    """Manual carrier tracking checkpoint note without altering terminal lifecycle rules."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=3, max_length=1000)
    location_text: Optional[str] = Field(default=None, max_length=200)
    event_timestamp: Optional[datetime] = None
    carrier_tracking_number: Optional[str] = Field(default=None, max_length=120)
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=120)


class ShipmentDispatchRequest(BaseModel):
    """Dispatch a CREATED or READY_FOR_DISPATCH shipment."""

    model_config = ConfigDict(extra="forbid")

    carrier_code: Optional[str] = Field(default=None, min_length=2, max_length=40)
    carrier_name: Optional[str] = Field(default=None, max_length=120)
    carrier_tracking_number: Optional[str] = Field(default=None, max_length=120)
    estimated_delivery_date: Optional[datetime] = None
    location_text: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=2000)


class ShipmentStatusUpdateRequest(BaseModel):
    """Controlled lifecycle status transition or manual tracking event."""

    model_config = ConfigDict(extra="forbid")

    target_status: ShipmentStatus
    description: Optional[str] = Field(default=None, max_length=1000)
    location_text: Optional[str] = Field(default=None, max_length=200)
    event_timestamp: Optional[datetime] = None
    carrier_tracking_number: Optional[str] = Field(default=None, max_length=120)
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=120)
    confirm_physical_return: bool = False
    target_inventory_id: Optional[UUID] = None


class DeliveryConfirmRequest(BaseModel):
    """Authorized recipient Proof-of-Delivery confirmation."""

    model_config = ConfigDict(extra="forbid")

    recipient_name: str = Field(min_length=2, max_length=160)
    delivery_notes: Optional[str] = Field(default=None, max_length=2000)
    proof_reference: Optional[str] = Field(default=None, max_length=255)
    proof_storage_key: Optional[str] = Field(default=None, max_length=500)
    verified_condition: bool = True
    confirmed_at: Optional[datetime] = None


class DeliveryExceptionCreateRequest(BaseModel):
    """Report a delay, damaged parcel, lost shipment, failed attempt, or return exception."""

    model_config = ConfigDict(extra="forbid")

    exception_type: DeliveryExceptionType
    severity: str = Field(default="MEDIUM", pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    description: str = Field(min_length=5, max_length=2000)
    update_shipment_status: bool = True


class DeliveryExceptionResolveRequest(BaseModel):
    """Update resolution status and audit notes on an open delivery exception."""

    model_config = ConfigDict(extra="forbid")

    status: DeliveryExceptionStatus
    resolution_notes: str = Field(min_length=3, max_length=2000)


class ShipmentItemResponse(BaseModel):
    """Shipment line item summary."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    shipment_id: UUID
    purchase_order_item_id: UUID
    part_id: Optional[UUID] = None
    source_inventory_id: Optional[UUID] = None
    part_number_snapshot: Optional[str] = None
    part_name_snapshot: Optional[str] = None
    shipped_quantity: int
    delivered_quantity: int
    unit: str


class ShipmentTrackingEventResponse(BaseModel):
    """Standardized tracking timeline event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    shipment_id: UUID
    actor_user_id: Optional[UUID] = None
    event_type: str
    status: ShipmentStatus
    milestone_code: Optional[ShipmentMilestoneCode] = None
    description: str
    location_text: Optional[str] = None
    source: str
    event_timestamp: datetime
    created_at: datetime


class ShipmentMilestoneResponse(BaseModel):
    """Normalized milestone entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    shipment_id: UUID
    milestone_code: ShipmentMilestoneCode
    title: str
    notes: Optional[str] = None
    location_text: Optional[str] = None
    occurred_at: datetime
    created_at: datetime


class DeliveryConfirmationResponse(BaseModel):
    """Sanitized POD summary — omits private raw proof_storage_key from public/cross-org fields."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    shipment_id: UUID
    confirmed_by_user_id: UUID
    confirmed_by_org_id: UUID
    recipient_name: str
    confirmed_at: datetime
    delivery_notes: Optional[str] = None
    proof_reference: Optional[str] = None
    has_proof_document: bool = False
    confirmation_source: str
    verified_condition: bool
    created_at: datetime


class DeliveryExceptionResponse(BaseModel):
    """Delivery exception record."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    shipment_id: UUID
    exception_type: DeliveryExceptionType
    severity: str
    description: str
    reported_by_org_id: UUID
    reported_by_user_id: UUID
    status: DeliveryExceptionStatus
    resolution_notes: Optional[str] = None
    resolved_by_user_id: Optional[UUID] = None
    resolved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class InventoryMovementResponse(BaseModel):
    """Auditable inventory fulfilment stock ledger entry."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    inventory_id: UUID
    purchase_order_item_id: UUID
    shipment_item_id: UUID
    movement_type: InventoryMovementType
    quantity: int
    before_available: int
    after_available: int
    before_reserved: int
    after_reserved: int
    notes: Optional[str] = None
    created_at: datetime


class ShipmentResponse(BaseModel):
    """Full buyer/supplier view of a Shipment, items, tracking events, milestones, POD, and exceptions."""

    id: UUID
    shipment_number: str
    purchase_order_id: UUID
    order_number: str
    supplier_organization_id: UUID
    supplier_organization_name: str
    buyer_organization_id: UUID
    buyer_organization_name: str
    created_by_user_id: UUID
    status: ShipmentStatus
    carrier_code: str
    carrier_name: Optional[str] = None
    tracking_number: str
    carrier_tracking_number: Optional[str] = None
    carrier_metadata: Dict[str, Any] = Field(default_factory=dict)
    origin_city: Optional[str] = None
    origin_state: Optional[str] = None
    origin_country: Optional[str] = None
    destination_city: Optional[str] = None
    destination_state: Optional[str] = None
    destination_country: Optional[str] = None
    destination_address: Optional[str] = None
    notes: Optional[str] = None
    dispatched_at: Optional[datetime] = None
    estimated_delivery_date: Optional[datetime] = None
    actual_delivery_date: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    items: List[ShipmentItemResponse] = Field(default_factory=list)
    tracking_events: List[ShipmentTrackingEventResponse] = Field(default_factory=list)
    milestones: List[ShipmentMilestoneResponse] = Field(default_factory=list)
    delivery_confirmation: Optional[DeliveryConfirmationResponse] = None
    exceptions: List[DeliveryExceptionResponse] = Field(default_factory=list)


class ShipmentListResponse(BaseModel):
    """Paginated Shipments list."""

    items: List[ShipmentResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class PurchaseOrderFulfilmentResponse(BaseModel):
    """Aggregated PO fulfilment progress across partial/multiple shipments and backorders."""

    purchase_order_id: UUID
    order_number: str
    po_status: PurchaseOrderStatus
    fulfilment_status: FulfilmentStatus
    supplier_organization_id: UUID
    supplier_organization_name: str
    buyer_organization_id: UUID
    buyer_organization_name: str
    total_ordered_quantity: int
    total_allocated_quantity: int
    total_shipped_quantity: int
    total_delivered_quantity: int
    total_cancelled_quantity: int
    total_returned_quantity: int
    total_outstanding_quantity: int
    backordered_quantity: int = 0
    is_backordered: bool = False
    fulfilment_percentage: float
    is_partially_fulfilled: bool
    is_fully_fulfilled: bool
    items: List[PurchaseOrderItemResponse]
    shipments: List[ShipmentResponse]


class BackorderCancelRequest(BaseModel):
    """Explicitly cancel unfulfilled/backordered quantity on a Purchase Order item."""

    model_config = ConfigDict(extra="forbid")

    purchase_order_item_id: Optional[UUID] = None
    cancel_quantity: int = Field(gt=0, le=1000000)
    reason: Optional[str] = Field(default=None, max_length=1000)


class EligiblePurchaseOrderListResponse(BaseModel):
    """Paginated list of supplier POs eligible for fulfilment / shipment creation."""

    items: List[PurchaseOrderFulfilmentResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
