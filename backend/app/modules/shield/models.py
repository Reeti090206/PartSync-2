from datetime import datetime
from typing import TYPE_CHECKING, List, Optional
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import (
    PartCondition,
    RequestUrgency,
    ShieldAvailabilityBand,
    ShieldConsentStatus,
    ShieldIntroductionStatus,
    ShieldMatchType,
    ShieldRequestStatus,
)

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.inventory.models import Inventory
    from app.modules.normalization.models import Part
    from app.modules.organizations.models import Organization


class ShieldRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Private spare-part requirement submitted by a buyer factory."""

    __tablename__ = "shield_requests"
    __table_args__ = (
        CheckConstraint("requested_quantity > 0", name="ck_shield_requests_qty_positive"),
        Index("idx_shield_requests_buyer_org", "buyer_org_id", "created_at"),
        Index("idx_shield_requests_status", "status"),
    )

    buyer_org_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    requested_part_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    normalized_part_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    part_name: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    urgency: Mapped[RequestUrgency] = mapped_column(
        SAEnum(RequestUrgency, name="request_urgency_enum", native_enum=False, length=20),
        nullable=False,
        default=RequestUrgency.MEDIUM,
        server_default=RequestUrgency.MEDIUM.value,
    )
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[ShieldRequestStatus] = mapped_column(
        SAEnum(ShieldRequestStatus, name="shield_request_status_enum", native_enum=False, length=20),
        nullable=False,
        default=ShieldRequestStatus.OPEN,
        server_default=ShieldRequestStatus.OPEN.value,
    )

    buyer_org: Mapped["Organization"] = relationship(foreign_keys=[buyer_org_id])
    created_by_user: Mapped["User"] = relationship(foreign_keys=[created_by_user_id])
    matches: Mapped[List["ShieldMatch"]] = relationship(
        back_populates="shield_request", cascade="all, delete-orphan"
    )


class ShieldMatch(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Privacy-preserving internal match linking a ShieldRequest to a supplier listing."""

    __tablename__ = "shield_matches"
    __table_args__ = (
        Index("idx_shield_matches_request", "shield_request_id"),
        Index("idx_shield_matches_supplier_org", "supplier_org_id", "introduction_status"),
    )

    shield_request_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("shield_requests.id", ondelete="CASCADE"),
        nullable=False,
    )
    supplier_org_id: Mapped[UUID] = mapped_column(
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
        ForeignKey("parts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    match_type: Mapped[ShieldMatchType] = mapped_column(
        SAEnum(ShieldMatchType, name="shield_match_type_enum", native_enum=False, length=30),
        nullable=False,
    )
    availability_band: Mapped[ShieldAvailabilityBand] = mapped_column(
        SAEnum(ShieldAvailabilityBand, name="shield_availability_band_enum", native_enum=False, length=20),
        nullable=False,
    )
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
        default=PartCondition.NEW,
        server_default=PartCondition.NEW.value,
    )
    region_label: Mapped[str] = mapped_column(String(120), nullable=False)
    anonymous_label: Mapped[str] = mapped_column(String(60), nullable=False)
    introduction_status: Mapped[ShieldIntroductionStatus] = mapped_column(
        SAEnum(
            ShieldIntroductionStatus,
            name="shield_introduction_status_enum",
            native_enum=False,
            length=30,
        ),
        nullable=False,
        default=ShieldIntroductionStatus.DISCOVERED,
        server_default=ShieldIntroductionStatus.DISCOVERED.value,
    )
    buyer_consent: Mapped[ShieldConsentStatus] = mapped_column(
        SAEnum(ShieldConsentStatus, name="shield_consent_status_enum", native_enum=False, length=20),
        nullable=False,
        default=ShieldConsentStatus.PENDING,
        server_default=ShieldConsentStatus.PENDING.value,
    )
    supplier_consent: Mapped[ShieldConsentStatus] = mapped_column(
        SAEnum(ShieldConsentStatus, name="shield_consent_status_enum", native_enum=False, length=20),
        nullable=False,
        default=ShieldConsentStatus.PENDING,
        server_default=ShieldConsentStatus.PENDING.value,
    )
    buyer_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    supplier_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    revealed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    shield_request: Mapped["ShieldRequest"] = relationship(back_populates="matches")
    supplier_org: Mapped["Organization"] = relationship(foreign_keys=[supplier_org_id])
    inventory: Mapped["Inventory"] = relationship(foreign_keys=[inventory_id])
    part: Mapped["Part"] = relationship(foreign_keys=[part_id])
