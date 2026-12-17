from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import Boolean, Computed, DateTime, Enum as SAEnum, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import AliasSourceType

if TYPE_CHECKING:
    from app.modules.inventory.models import Inventory
    from app.modules.procurement.models import PartRequest


class Part(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Network-wide canonical spare part catalog (separate from organization inventory)."""

    __tablename__ = "parts"
    __table_args__ = (
        Index("idx_parts_category", "category"),
        Index("idx_parts_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "idx_parts_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "idx_parts_pn_trgm",
            "canonical_part_number",
            postgresql_using="gin",
            postgresql_ops={"canonical_part_number": "gin_trgm_ops"},
        ),
        Index(
            "idx_parts_specs",
            "specs",
            postgresql_using="gin",
            postgresql_ops={"specs": "jsonb_path_ops"},
        ),
    )

    canonical_part_number: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    manufacturer: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    specs: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    search_vector: Mapped[Optional[object]] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(canonical_part_number, '') || ' ' || "
            "coalesce(name, '') || ' ' || coalesce(category, '') || ' ' || coalesce(description, ''))",
            persisted=True,
        ),
        nullable=True,
    )
    is_synthetic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")

    aliases: Mapped[List["PartAlias"]] = relationship(back_populates="part", cascade="all, delete-orphan")
    inventory_listings: Mapped[List["Inventory"]] = relationship(back_populates="part")
    part_requests: Mapped[List["PartRequest"]] = relationship(back_populates="part")


class PartAlias(UUIDPrimaryKeyMixin, Base):
    """Maps raw/vendor/legacy part numbers and description variants to a canonical part."""

    __tablename__ = "part_aliases"
    __table_args__ = (
        Index("idx_part_aliases_part_id", "part_id"),
        Index(
            "idx_part_aliases_pn_trgm",
            "alias_part_number",
            postgresql_using="gin",
            postgresql_ops={"alias_part_number": "gin_trgm_ops"},
        ),
        Index(
            "idx_part_aliases_desc_trgm",
            "alias_description",
            postgresql_using="gin",
            postgresql_ops={"alias_description": "gin_trgm_ops"},
        ),
    )

    part_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="CASCADE"),
        nullable=False,
    )
    alias_part_number: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    alias_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_type: Mapped[AliasSourceType] = mapped_column(
        SAEnum(AliasSourceType, name="alias_source_type_enum", native_enum=False, length=30),
        nullable=False,
        default=AliasSourceType.IMPORT,
        server_default=AliasSourceType.IMPORT.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    part: Mapped["Part"] = relationship(back_populates="aliases")
