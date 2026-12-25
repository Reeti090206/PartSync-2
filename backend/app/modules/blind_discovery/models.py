from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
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
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.enums import PartCondition


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BlindDiscoveryMatch(UUIDPrimaryKeyMixin, Base):
    """Server-side mapping from an opaque anonymous supplier ref to the real inventory & org."""

    __tablename__ = "blind_discovery_matches"
    __table_args__ = (
        Index("idx_blind_matches_buyer", "buyer_organization_id"),
        Index("idx_blind_matches_ref", "anon_supplier_ref", unique=True),
    )

    anon_supplier_ref: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    buyer_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    inventory_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="CASCADE"),
        nullable=False,
    )
    part_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="CASCADE"),
        nullable=False,
    )
    match_type: Mapped[str] = mapped_column(String(30), nullable=False, default="EXACT")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )


class BlindRequest(UUIDPrimaryKeyMixin, Base):
    """Anonymous procurement request between a buyer and a hidden supplier, with mutual disclosure."""

    __tablename__ = "blind_requests"
    __table_args__ = (
        CheckConstraint("required_quantity > 0", name="ck_blind_requests_qty_positive"),
        Index("idx_blind_requests_buyer", "buyer_organization_id", "status"),
        Index("idx_blind_requests_supplier", "supplier_organization_id", "status"),
    )

    request_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    match_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("blind_discovery_matches.id", ondelete="RESTRICT"),
        nullable=False,
    )
    anon_buyer_ref: Mapped[str] = mapped_column(String(24), nullable=False)
    anon_supplier_ref: Mapped[str] = mapped_column(String(24), nullable=False)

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
    supplier_organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    inventory_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="RESTRICT"),
        nullable=False,
    )
    part_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="RESTRICT"),
        nullable=False,
    )

    requested_part_number: Mapped[str] = mapped_column(String(120), nullable=False)
    requested_part_name: Mapped[str] = mapped_column(String(255), nullable=False)
    required_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    specifications: Mapped[Dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    delivery_requirements: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING", server_default="PENDING")

    # Mutual two-party identity disclosure state
    disclosure_status: Mapped[str] = mapped_column(String(30), nullable=False, default="HIDDEN", server_default="HIDDEN")
    disclosure_requested_by: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    buyer_disclosure_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    supplier_disclosure_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    disclosed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    accepted_offer_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    purchase_order_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    offers: Mapped[List["BlindOffer"]] = relationship(
        back_populates="blind_request",
        cascade="all, delete-orphan",
        order_by="BlindOffer.created_at",
    )


class BlindOffer(UUIDPrimaryKeyMixin, Base):
    """Supplier offer submitted anonymously against a BlindRequest."""

    __tablename__ = "blind_offers"
    __table_args__ = (
        CheckConstraint("offered_quantity > 0", name="ck_blind_offers_qty_positive"),
        CheckConstraint("unit_price >= 0", name="ck_blind_offers_price_non_negative"),
        Index("idx_blind_offers_request", "blind_request_id"),
    )

    blind_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("blind_requests.id", ondelete="CASCADE"),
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
    offered_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
        default=PartCondition.NEW,
        server_default=PartCondition.NEW.value,
    )
    delivery_estimate: Mapped[str] = mapped_column(String(120), nullable=False, default="2-3 business days")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="SUBMITTED", server_default="SUBMITTED")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    blind_request: Mapped["BlindRequest"] = relationship(back_populates="offers")
