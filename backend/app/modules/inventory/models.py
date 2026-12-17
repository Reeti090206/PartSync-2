from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, List, Optional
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
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import InventoryVerificationStatus, PartCondition

if TYPE_CHECKING:
    from app.modules.imports.models import InventoryImport
    from app.modules.normalization.models import Part
    from app.modules.organizations.models import Organization
    from app.modules.procurement.models import Reservation, SupplierOffer


class Inventory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Organization-specific stock listing linked to a canonical part."""

    __tablename__ = "inventory"
    __table_args__ = (
        UniqueConstraint("organization_id", "part_id", "condition", name="uq_inventory_org_part_cond"),
        CheckConstraint("available_quantity >= 0", name="ck_inventory_available_non_negative"),
        CheckConstraint("reserved_quantity >= 0", name="ck_inventory_reserved_non_negative"),
        CheckConstraint("reserved_quantity <= available_quantity", name="ck_inventory_reserved_lte_available"),
        CheckConstraint("unit_price IS NULL OR unit_price >= 0", name="ck_inventory_price_non_negative"),
        Index("idx_inventory_part_id", "part_id"),
        Index("idx_inventory_org_id", "organization_id"),
        Index(
            "idx_inventory_available_stock",
            "part_id",
            postgresql_where=text("(available_quantity - reserved_quantity) > 0"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    part_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    original_part_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    original_name: Mapped[str] = mapped_column(Text, nullable=False)
    condition: Mapped[PartCondition] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=False,
        default=PartCondition.NEW,
        server_default=PartCondition.NEW.value,
    )
    available_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    unit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR", server_default="INR")
    warehouse_location: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    verification_status: Mapped[InventoryVerificationStatus] = mapped_column(
        SAEnum(
            InventoryVerificationStatus,
            name="inventory_verification_status_enum",
            native_enum=False,
            length=20,
        ),
        nullable=False,
        default=InventoryVerificationStatus.VERIFIED,
        server_default=InventoryVerificationStatus.VERIFIED.value,
    )
    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    import_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory_imports.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    organization: Mapped["Organization"] = relationship(back_populates="inventory_items")
    part: Mapped["Part"] = relationship(back_populates="inventory_listings")
    import_job: Mapped[Optional["InventoryImport"]] = relationship(back_populates="inventory_items")
    supplier_offers: Mapped[List["SupplierOffer"]] = relationship(back_populates="inventory")
    reservations: Mapped[List["Reservation"]] = relationship(back_populates="inventory")

    @property
    def free_quantity(self) -> int:
        return max(0, self.available_quantity - self.reserved_quantity)
