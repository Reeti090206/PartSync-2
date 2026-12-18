from __future__ import annotations

from datetime import datetime, timezone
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
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.enums import RFQStatus, RFQTargetStatus, RequestUrgency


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
