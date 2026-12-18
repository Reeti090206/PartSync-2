from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.enums import (
    DeliveryExceptionStatus,
    DeliveryExceptionType,
    InventoryMovementType,
    ShipmentMilestoneCode,
    ShipmentStatus,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Shipment(UUIDPrimaryKeyMixin, Base):
    """Supplier-issued shipment fulfilling one or more PurchaseOrderItems."""

    __tablename__ = "shipments"
    __table_args__ = (
        UniqueConstraint("supplier_organization_id", "idempotency_key", name="uq_shipments_supplier_idem"),
        Index("idx_shipments_po_status", "purchase_order_id", "status"),
        Index("idx_shipments_supplier_status", "supplier_organization_id", "status"),
        Index("idx_shipments_buyer_status", "buyer_organization_id", "status"),
        Index("idx_shipments_tracking_number", "tracking_number"),
    )

    shipment_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True, index=True)
    purchase_order_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="RESTRICT"),
        nullable=False,
    )
    supplier_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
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
    status: Mapped[ShipmentStatus] = mapped_column(
        SAEnum(ShipmentStatus, name="shipment_status_enum", native_enum=False, length=30),
        nullable=False,
        default=ShipmentStatus.CREATED,
        server_default=ShipmentStatus.CREATED.value,
    )
    carrier_code: Mapped[str] = mapped_column(
        String(40), nullable=False, default="INTERNAL", server_default="INTERNAL"
    )
    carrier_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    tracking_number: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    carrier_tracking_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    carrier_metadata: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    origin_city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    origin_state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    origin_country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    destination_city: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    destination_state: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    destination_country: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    destination_address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    dispatched_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_delivery_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    actual_delivery_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    purchase_order = relationship("PurchaseOrder", foreign_keys=[purchase_order_id])
    supplier_organization = relationship("Organization", foreign_keys=[supplier_organization_id])
    buyer_organization = relationship("Organization", foreign_keys=[buyer_organization_id])
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    items: Mapped[List["ShipmentItem"]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="ShipmentItem.created_at",
    )
    tracking_events: Mapped[List["ShipmentTrackingEvent"]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="ShipmentTrackingEvent.event_timestamp",
    )
    milestones: Mapped[List["ShipmentMilestone"]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="ShipmentMilestone.occurred_at",
    )
    delivery_confirmation: Mapped[Optional["DeliveryConfirmation"]] = relationship(
        back_populates="shipment",
        uselist=False,
        cascade="all, delete-orphan",
    )
    exceptions: Mapped[List["DeliveryException"]] = relationship(
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="DeliveryException.created_at",
    )


class ShipmentItem(UUIDPrimaryKeyMixin, Base):
    """Individual PurchaseOrderItem quantity allocation included in a Shipment."""

    __tablename__ = "shipment_items"
    __table_args__ = (
        CheckConstraint("shipped_quantity > 0", name="ck_shipment_items_qty_positive"),
        CheckConstraint("delivered_quantity >= 0", name="ck_shipment_items_deliv_non_neg"),
        CheckConstraint("delivered_quantity <= shipped_quantity", name="ck_shipment_items_deliv_lte_shipped"),
        UniqueConstraint("shipment_id", "purchase_order_item_id", name="uq_shipment_items_po_item"),
        Index("idx_shipment_items_shipment", "shipment_id"),
        Index("idx_shipment_items_po_item", "purchase_order_item_id"),
    )

    shipment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
    )
    purchase_order_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("purchase_order_items.id", ondelete="RESTRICT"),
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
    shipped_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    delivered_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="units", server_default="units")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="items")
    purchase_order_item = relationship("PurchaseOrderItem", foreign_keys=[purchase_order_item_id])
    part = relationship("Part", foreign_keys=[part_id])


class ShipmentTrackingEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only chronological tracking update for a Shipment."""

    __tablename__ = "shipment_tracking_events"
    __table_args__ = (
        UniqueConstraint("shipment_id", "idempotency_key", name="uq_tracking_events_ship_idem"),
        Index("idx_tracking_events_shipment_ts", "shipment_id", "event_timestamp"),
    )

    shipment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_user_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[ShipmentStatus] = mapped_column(
        SAEnum(ShipmentStatus, name="shipment_status_enum", native_enum=False, length=30),
        nullable=False,
    )
    milestone_code: Mapped[Optional[ShipmentMilestoneCode]] = mapped_column(
        SAEnum(ShipmentMilestoneCode, name="shipment_milestone_enum", native_enum=False, length=30),
        nullable=True,
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    location_text: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="SUPPLIER_MANUAL", server_default="SUPPLIER_MANUAL")
    event_timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    raw_payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="tracking_events")


class ShipmentMilestone(UUIDPrimaryKeyMixin, Base):
    """Normalized logistics milestone progression entry."""

    __tablename__ = "shipment_milestones"
    __table_args__ = (
        Index("idx_shipment_milestones_ship_ts", "shipment_id", "occurred_at"),
    )

    shipment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
    )
    milestone_code: Mapped[ShipmentMilestoneCode] = mapped_column(
        SAEnum(ShipmentMilestoneCode, name="shipment_milestone_enum", native_enum=False, length=30),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    location_text: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    recorded_by_user_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="milestones")


class DeliveryConfirmation(UUIDPrimaryKeyMixin, Base):
    """Auditable Proof-of-Delivery confirmation recorded distinctly from carrier tracking."""

    __tablename__ = "delivery_confirmations"
    __table_args__ = (
        UniqueConstraint("shipment_id", name="uq_delivery_confirmations_shipment"),
    )

    shipment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
    )
    confirmed_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    confirmed_by_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recipient_name: Mapped[str] = mapped_column(String(160), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    delivery_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    proof_reference: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Private storage object key — never returned directly on unauthorized or unauthenticated calls
    proof_storage_key: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    confirmation_source: Mapped[str] = mapped_column(
        String(40), nullable=False, default="BUYER_RECEIPT", server_default="BUYER_RECEIPT"
    )
    verified_condition: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    audit_metadata: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="delivery_confirmation")


class DeliveryException(UUIDPrimaryKeyMixin, Base):
    """Structured delivery exception, delay, damage, or return investigation record."""

    __tablename__ = "delivery_exceptions"
    __table_args__ = (
        Index("idx_delivery_exceptions_ship_status", "shipment_id", "status"),
    )

    shipment_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
    )
    exception_type: Mapped[DeliveryExceptionType] = mapped_column(
        SAEnum(DeliveryExceptionType, name="delivery_exception_type_enum", native_enum=False, length=30),
        nullable=False,
    )
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="MEDIUM", server_default="MEDIUM")
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reported_by_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reported_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[DeliveryExceptionStatus] = mapped_column(
        SAEnum(DeliveryExceptionStatus, name="delivery_exception_status_enum", native_enum=False, length=20),
        nullable=False,
        default=DeliveryExceptionStatus.OPEN,
        server_default=DeliveryExceptionStatus.OPEN.value,
    )
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resolved_by_user_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
        server_default=func.now(),
    )

    shipment: Mapped["Shipment"] = relationship(back_populates="exceptions")


class InventoryFulfilmentMovement(UUIDPrimaryKeyMixin, Base):
    """Idempotent ledger linking shipment item actions to Inventory stock quantity mutations."""

    __tablename__ = "inventory_fulfilment_movements"
    __table_args__ = (
        UniqueConstraint("shipment_item_id", "movement_type", name="uq_inv_movement_item_type"),
        Index("idx_inv_movements_inventory", "inventory_id", "created_at"),
        Index("idx_inv_movements_po_item", "purchase_order_item_id"),
    )

    inventory_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="RESTRICT"),
        nullable=False,
    )
    purchase_order_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("purchase_order_items.id", ondelete="RESTRICT"),
        nullable=False,
    )
    shipment_item_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shipment_items.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_user_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    movement_type: Mapped[InventoryMovementType] = mapped_column(
        SAEnum(InventoryMovementType, name="inventory_movement_type_enum", native_enum=False, length=40),
        nullable=False,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    before_available: Mapped[int] = mapped_column(Integer, nullable=False)
    after_available: Mapped[int] = mapped_column(Integer, nullable=False)
    before_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    after_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
