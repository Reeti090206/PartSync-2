from datetime import datetime
from typing import TYPE_CHECKING, List, Optional
from uuid import UUID

from geoalchemy2 import Geography
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import OrgType, VerificationStatus

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.imports.models import InventoryImport
    from app.modules.inventory.models import Inventory
    from app.modules.procurement.models import Notification, PartRequest, Reservation, SupplierOffer


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Factory, Supplier/Dealer, Repair Shop, or Network Admin organization."""

    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_orgs_latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_orgs_longitude_range"),
        CheckConstraint("blind_min_order_quantity >= 1", name="ck_orgs_blind_min_qty_positive"),
        Index("idx_orgs_type_status", "org_type", "verification_status"),
        Index("idx_orgs_location", "location", postgresql_using="gist"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    org_type: Mapped[OrgType] = mapped_column(
        SAEnum(OrgType, name="org_type_enum", native_enum=False, length=30),
        nullable=False,
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        SAEnum(VerificationStatus, name="verification_status_enum", native_enum=False, length=20),
        nullable=False,
        default=VerificationStatus.PENDING,
        server_default=VerificationStatus.PENDING.value,
    )
    address: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    state: Mapped[str] = mapped_column(String(100), nullable=False)
    country: Mapped[str] = mapped_column(String(100), nullable=False, default="India", server_default="India")
    postal_code: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    location: Mapped[object] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=False),
        nullable=False,
    )
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    # Supplier discovery & privacy configuration (Phase 6)
    is_discoverable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    public_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    supplier_categories: Mapped[List[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
        server_default="[]",
    )
    supported_manufacturers: Mapped[List[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
        server_default="[]",
    )
    hide_exact_coordinates: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    show_public_contact: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    public_contact_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    public_contact_phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    # Blind Inventory Discovery privacy preferences (Phase 1)
    blind_discovery_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    blind_allow_exact_match: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    blind_allow_potential_match: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    blind_min_order_quantity: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    blind_permitted_categories: Mapped[List[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
        server_default="[]",
    )

    users: Mapped[List["User"]] = relationship(back_populates="organization", cascade="all, delete-orphan")
    inventory_items: Mapped[List["Inventory"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    inventory_imports: Mapped[List["InventoryImport"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    part_requests: Mapped[List["PartRequest"]] = relationship(
        back_populates="requester_org", cascade="all, delete-orphan"
    )
    supplier_offers: Mapped[List["SupplierOffer"]] = relationship(
        back_populates="supplier_org", cascade="all, delete-orphan"
    )
    buyer_reservations: Mapped[List["Reservation"]] = relationship(
        foreign_keys="Reservation.buyer_org_id", back_populates="buyer_org"
    )
    supplier_reservations: Mapped[List["Reservation"]] = relationship(
        foreign_keys="Reservation.supplier_org_id", back_populates="supplier_org"
    )
    verification_logs: Mapped[List["VerificationLog"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )
    notifications: Mapped[List["Notification"]] = relationship(
        back_populates="organization", cascade="all, delete-orphan"
    )


class VerificationLog(UUIDPrimaryKeyMixin, Base):
    """Audit trail of Network Admin verification actions on organizations."""

    __tablename__ = "verification_logs"
    __table_args__ = (Index("idx_verification_logs_org", "organization_id", "created_at"),)

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    admin_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    previous_status: Mapped[VerificationStatus] = mapped_column(
        SAEnum(VerificationStatus, name="verification_status_enum", native_enum=False, length=20),
        nullable=False,
    )
    new_status: Mapped[VerificationStatus] = mapped_column(
        SAEnum(VerificationStatus, name="verification_status_enum", native_enum=False, length=20),
        nullable=False,
    )
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    organization: Mapped["Organization"] = relationship(back_populates="verification_logs")
    admin_user: Mapped["User"] = relationship(back_populates="verification_actions")
