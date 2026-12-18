from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.enums import (
    FulfilmentStatus,
    PartCondition,
    PurchaseOrderStatus,
    QuotationStatus,
    RFQStatus,
    RFQTargetStatus,
    RequestUrgency,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RFQ(UUIDPrimaryKeyMixin, Base):
    """Buyer Request for Quotation supporting single or multi-supplier outreach."""

    __tablename__ = "rfqs"
    __table_args__ = (
        CheckConstraint("required_quantity > 0", name="ck_rfqs_required_qty_positive"),
        UniqueConstraint("buyer_organization_id", "idempotency_key", name="uq_rfqs_buyer_idempotency"),
        Index("idx_rfqs_buyer_status", "buyer_organization_id", "status"),
        Index("idx_rfqs_part_id", "part_id"),
    )

    rfq_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    buyer_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    part_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_part_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    requested_part_name: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_manufacturer: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    required_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="units", server_default="units")
    required_delivery_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivery_city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    delivery_state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    delivery_country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    technical_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    urgency: Mapped[RequestUrgency] = mapped_column(
        SAEnum(RequestUrgency, name="request_urgency_enum", native_enum=False, length=20),
        nullable=False,
        default=RequestUrgency.MEDIUM,
        server_default=RequestUrgency.MEDIUM.value,
    )
    status: Mapped[RFQStatus] = mapped_column(
        SAEnum(RFQStatus, name="rfq_status_enum", native_enum=False, length=30),
        nullable=False,
        default=RFQStatus.DRAFT,
        server_default=RFQStatus.DRAFT.value,
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    selected_quotation_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    buyer_organization = relationship("Organization", foreign_keys=[buyer_organization_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    part = relationship("Part", foreign_keys=[part_id])
    targets: Mapped[List["RFQTarget"]] = relationship(
        back_populates="rfq",
        cascade="all, delete-orphan",
        order_by="RFQTarget.created_at",
    )


class RFQTarget(UUIDPrimaryKeyMixin, Base):
    """Per-supplier invitation and response tracking for an RFQ."""

    __tablename__ = "rfq_targets"
    __table_args__ = (
        UniqueConstraint("rfq_id", "supplier_organization_id", name="uq_rfq_targets_rfq_supplier"),
        Index("idx_rfq_targets_supplier_status", "supplier_organization_id", "target_status"),
    )

    rfq_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rfqs.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_inventory_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_status: Mapped[RFQTargetStatus] = mapped_column(
        SAEnum(RFQTargetStatus, name="rfq_target_status_enum", native_enum=False, length=20),
        nullable=False,
        default=RFQTargetStatus.PENDING,
        server_default=RFQTargetStatus.PENDING.value,
    )
    invited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    supplier_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    rfq: Mapped["RFQ"] = relationship(back_populates="targets")
    supplier_organization = relationship("Organization", foreign_keys=[supplier_organization_id])
    source_inventory = relationship("Inventory", foreign_keys=[source_inventory_id])


class ProcurementEvent(UUIDPrimaryKeyMixin, Base):
    """Immutable append-only audit event stream for RFQs, Quotations, and Purchase Orders."""

    __tablename__ = "procurement_events"
    __table_args__ = (
        Index("idx_procurement_events_entity", "entity_type", "entity_id", "created_at"),
        Index("idx_procurement_events_org", "organization_id", "created_at"),
    )

    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    organization_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_user_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    previous_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    new_status: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )


class Quotation(UUIDPrimaryKeyMixin, Base):
    """Supplier quotation responding to a targeted buyer RFQ with version tracking."""

    __tablename__ = "quotations"
    __table_args__ = (
        CheckConstraint("unit_price > 0", name="ck_quotations_unit_price_positive"),
        CheckConstraint("offered_quantity > 0", name="ck_quotations_qty_positive"),
        CheckConstraint("lead_time_days >= 0", name="ck_quotations_lead_time_non_negative"),
        UniqueConstraint("rfq_id", "supplier_organization_id", name="uq_quotations_rfq_supplier"),
        Index("idx_quotations_rfq_status", "rfq_id", "status"),
        Index("idx_quotations_supplier_status", "supplier_organization_id", "status"),
    )

    quotation_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    rfq_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rfqs.id", ondelete="CASCADE"),
        nullable=False,
    )
    rfq_target_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rfq_targets.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    submitted_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    part_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_inventory_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="SET NULL"),
        nullable=True,
    )
    compatibility_classification: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="EXACT",
        server_default="EXACT",
    )
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    offered_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
        default=PartCondition.NEW,
        server_default=PartCondition.NEW.value,
    )
    warranty_terms: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[QuotationStatus] = mapped_column(
        SAEnum(QuotationStatus, name="quotation_status_enum", native_enum=False, length=20),
        nullable=False,
        default=QuotationStatus.PENDING,
        server_default=QuotationStatus.PENDING.value,
    )
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    rfq: Mapped["RFQ"] = relationship("RFQ", foreign_keys=[rfq_id])
    rfq_target: Mapped["RFQTarget"] = relationship("RFQTarget", foreign_keys=[rfq_target_id])
    supplier_organization = relationship("Organization", foreign_keys=[supplier_organization_id])
    submitted_by_user = relationship("User", foreign_keys=[submitted_by_user_id])
    part = relationship("Part", foreign_keys=[part_id])
    versions: Mapped[List["QuotationVersion"]] = relationship(
        back_populates="quotation",
        cascade="all, delete-orphan",
        order_by="QuotationVersion.version_number",
    )


class QuotationVersion(UUIDPrimaryKeyMixin, Base):
    """Immutable historical snapshot created on each quotation submission or revision."""

    __tablename__ = "quotation_versions"
    __table_args__ = (
        UniqueConstraint("quotation_id", "version_number", name="uq_quotation_versions_num"),
        Index("idx_quotation_versions_quote", "quotation_id", "version_number"),
    )

    quotation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quotations.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    submitted_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    compatibility_classification: Mapped[str] = mapped_column(String(40), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    offered_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, nullable=False)
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
    )
    warranty_terms: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )

    quotation: Mapped["Quotation"] = relationship(back_populates="versions")


class PurchaseOrder(UUIDPrimaryKeyMixin, Base):
    """Formal B2B Purchase Order linking buyer and verified supplier through controlled fulfilment."""

    __tablename__ = "purchase_orders"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_po_qty_positive"),
        CheckConstraint("unit_price > 0", name="ck_po_unit_price_positive"),
        CheckConstraint("total_amount > 0", name="ck_po_total_amount_positive"),
        UniqueConstraint("buyer_organization_id", "idempotency_key", name="uq_po_buyer_idempotency"),
        Index("idx_po_buyer_status", "buyer_organization_id", "status"),
        Index("idx_po_supplier_status", "supplier_organization_id", "status"),
        Index("idx_po_quotation_id", "quotation_id"),
    )

    order_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    buyer_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    supplier_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rfq_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("rfqs.id", ondelete="SET NULL"),
        nullable=True,
    )
    quotation_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("quotations.id", ondelete="SET NULL"),
        nullable=True,
    )
    part_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="SET NULL"),
        nullable=True,
    )
    part_number_snapshot: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    part_name_snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="units", server_default="units")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
        default=PartCondition.NEW,
        server_default=PartCondition.NEW.value,
    )
    delivery_city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    delivery_state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    delivery_country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    delivery_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    carrier_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    shipping_reference: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    expected_delivery_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[PurchaseOrderStatus] = mapped_column(
        SAEnum(PurchaseOrderStatus, name="purchase_order_status_enum", native_enum=False, length=20),
        nullable=False,
        default=PurchaseOrderStatus.DRAFT,
        server_default=PurchaseOrderStatus.DRAFT.value,
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    shipped_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fulfilment_status: Mapped[FulfilmentStatus] = mapped_column(
        SAEnum(FulfilmentStatus, name="fulfilment_status_enum", native_enum=False, length=30),
        nullable=False,
        default=FulfilmentStatus.UNFULFILLED,
        server_default=FulfilmentStatus.UNFULFILLED.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    buyer_organization = relationship("Organization", foreign_keys=[buyer_organization_id])
    supplier_organization = relationship("Organization", foreign_keys=[supplier_organization_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    rfq = relationship("RFQ", foreign_keys=[rfq_id])
    quotation = relationship("Quotation", foreign_keys=[quotation_id])
    part = relationship("Part", foreign_keys=[part_id])
    items: Mapped[List["PurchaseOrderItem"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="PurchaseOrderItem.line_number",
    )


class PurchaseOrderItem(UUIDPrimaryKeyMixin, Base):
    """Normalized Purchase Order line item tracking ordered, allocated, shipped, delivered, and backorder qty."""

    __tablename__ = "purchase_order_items"
    __table_args__ = (
        CheckConstraint("ordered_quantity > 0", name="ck_po_items_ordered_positive"),
        CheckConstraint("allocated_quantity >= 0", name="ck_po_items_allocated_non_neg"),
        CheckConstraint("shipped_quantity >= 0", name="ck_po_items_shipped_non_neg"),
        CheckConstraint("delivered_quantity >= 0", name="ck_po_items_delivered_non_neg"),
        CheckConstraint("cancelled_quantity >= 0", name="ck_po_items_cancelled_non_neg"),
        CheckConstraint("returned_quantity >= 0", name="ck_po_items_returned_non_neg"),
        UniqueConstraint("purchase_order_id", "line_number", name="uq_po_items_line"),
        Index("idx_po_items_po", "purchase_order_id"),
        Index("idx_po_items_inventory", "source_inventory_id"),
    )

    purchase_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    part_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_inventory_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="SET NULL"),
        nullable=True,
    )
    part_number_snapshot: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    part_name_snapshot: Mapped[str] = mapped_column(String(255), nullable=False)
    ordered_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    allocated_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    shipped_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    delivered_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cancelled_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    returned_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="units", server_default="units")
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
        default=PartCondition.NEW,
        server_default=PartCondition.NEW.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    purchase_order: Mapped["PurchaseOrder"] = relationship(back_populates="items")
    part = relationship("Part", foreign_keys=[part_id])
    source_inventory = relationship("Inventory", foreign_keys=[source_inventory_id])

    @property
    def outstanding_quantity(self) -> int:
        active_committed = max(0, self.allocated_quantity + self.shipped_quantity - self.returned_quantity)
        return max(0, self.ordered_quantity - self.cancelled_quantity - active_committed)
