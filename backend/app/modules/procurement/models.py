from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import OfferStatus, RequestStatus, RequestUrgency, ReservationStatus, TransactionEventType

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.inventory.models import Inventory
    from app.modules.normalization.models import Part
    from app.modules.organizations.models import Organization


class PartRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Urgent or standard procurement request created by a Factory."""

    __tablename__ = "part_requests"
    __table_args__ = (
        CheckConstraint("quantity_needed > 0", name="ck_requests_qty_needed_positive"),
        CheckConstraint("quantity_fulfilled >= 0", name="ck_requests_qty_fulfilled_non_negative"),
        CheckConstraint("max_distance_km > 0", name="ck_requests_max_distance_positive"),
        Index("idx_requests_requester", "requester_org_id", "status"),
        Index("idx_requests_part_status", "part_id", "status"),
    )

    requester_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    part_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_part_number: Mapped[str] = mapped_column(String(120), nullable=False)
    requested_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quantity_needed: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_fulfilled: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    urgency: Mapped[RequestUrgency] = mapped_column(
        SAEnum(RequestUrgency, name="request_urgency_enum", native_enum=False, length=20),
        nullable=False,
        default=RequestUrgency.HIGH,
        server_default=RequestUrgency.HIGH.value,
    )
    max_distance_km: Mapped[int] = mapped_column(Integer, nullable=False, default=100, server_default="100")
    allow_alternatives: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    status: Mapped[RequestStatus] = mapped_column(
        SAEnum(RequestStatus, name="request_status_enum", native_enum=False, length=30),
        nullable=False,
        default=RequestStatus.OPEN,
        server_default=RequestStatus.OPEN.value,
    )
    needed_by: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    requester_org: Mapped["Organization"] = relationship(back_populates="part_requests")
    creator: Mapped["User"] = relationship(back_populates="created_requests")
    part: Mapped[Optional["Part"]] = relationship(back_populates="part_requests")
    offers: Mapped[List["SupplierOffer"]] = relationship(back_populates="request", cascade="all, delete-orphan")
    reservations: Mapped[List["Reservation"]] = relationship(back_populates="request")


class SupplierOffer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Offer submitted by a supplier/factory/repair shop against a part request."""

    __tablename__ = "supplier_offers"
    __table_args__ = (
        CheckConstraint("offered_quantity > 0", name="ck_offers_qty_positive"),
        CheckConstraint("unit_price >= 0", name="ck_offers_price_non_negative"),
        CheckConstraint("lead_time_hours >= 0", name="ck_offers_lead_time_non_negative"),
        Index("idx_offers_request_status", "request_id", "status"),
        Index("idx_offers_supplier", "supplier_org_id", "status"),
    )

    request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("part_requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    inventory_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="RESTRICT"),
        nullable=False,
    )
    submitted_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    offered_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    lead_time_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24, server_default="24")
    is_alternative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[OfferStatus] = mapped_column(
        SAEnum(OfferStatus, name="offer_status_enum", native_enum=False, length=20),
        nullable=False,
        default=OfferStatus.PENDING,
        server_default=OfferStatus.PENDING.value,
    )

    request: Mapped["PartRequest"] = relationship(back_populates="offers")
    supplier_org: Mapped["Organization"] = relationship(back_populates="supplier_offers")
    inventory: Mapped["Inventory"] = relationship(back_populates="supplier_offers")
    submitter: Mapped["User"] = relationship(back_populates="submitted_offers")
    reservation: Mapped[Optional["Reservation"]] = relationship(back_populates="offer", uselist=False)


class Reservation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Stock reservation created when a buyer accepts a supplier offer."""

    __tablename__ = "reservations"
    __table_args__ = (
        CheckConstraint("quantity_reserved > 0", name="ck_reservations_qty_positive"),
        CheckConstraint("total_price >= 0", name="ck_reservations_total_price_non_negative"),
        Index("idx_reservations_buyer", "buyer_org_id", "status"),
        Index("idx_reservations_supplier", "supplier_org_id", "status"),
        Index("idx_reservations_inventory", "inventory_id", "status"),
    )

    offer_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("supplier_offers.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("part_requests.id", ondelete="RESTRICT"),
        nullable=False,
    )
    inventory_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="RESTRICT"),
        nullable=False,
    )
    buyer_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    supplier_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantity_reserved: Mapped[int] = mapped_column(Integer, nullable=False)
    total_price: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[ReservationStatus] = mapped_column(
        SAEnum(ReservationStatus, name="reservation_status_enum", native_enum=False, length=20),
        nullable=False,
        default=ReservationStatus.ACTIVE,
        server_default=ReservationStatus.ACTIVE.value,
    )
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    offer: Mapped["SupplierOffer"] = relationship(back_populates="reservation")
    request: Mapped["PartRequest"] = relationship(back_populates="reservations")
    inventory: Mapped["Inventory"] = relationship(back_populates="reservations")
    buyer_org: Mapped["Organization"] = relationship(
        foreign_keys=[buyer_org_id], back_populates="buyer_reservations"
    )
    supplier_org: Mapped["Organization"] = relationship(
        foreign_keys=[supplier_org_id], back_populates="supplier_reservations"
    )
    transactions: Mapped[List["Transaction"]] = relationship(back_populates="reservation")


class Transaction(UUIDPrimaryKeyMixin, Base):
    """Immutable ledger of reservation and fulfillment state changes."""

    __tablename__ = "transactions"
    __table_args__ = (Index("idx_transactions_reservation", "reservation_id", "created_at"),)

    reservation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("reservations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    actor_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    event_type: Mapped[TransactionEventType] = mapped_column(
        SAEnum(TransactionEventType, name="transaction_event_type_enum", native_enum=False, length=40),
        nullable=False,
    )
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    event_metadata: Mapped[Dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default="{}"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    reservation: Mapped["Reservation"] = relationship(back_populates="transactions")
    actor_user: Mapped["User"] = relationship(back_populates="transactions")


class Notification(UUIDPrimaryKeyMixin, Base):
    """In-app notifications for procurement requests, offers, reservations, and verification updates."""

    __tablename__ = "notifications"
    __table_args__ = (Index("idx_notifications_org_unread", "organization_id", "is_read", "created_at"),)

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
    )
    notification_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    reference_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    reference_id: Mapped[Optional[UUID]] = mapped_column(PG_UUID(as_uuid=True), nullable=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    organization: Mapped["Organization"] = relationship(back_populates="notifications")
    user: Mapped[Optional["User"]] = relationship(back_populates="notifications")
