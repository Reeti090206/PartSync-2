from datetime import datetime
from typing import TYPE_CHECKING, Any, List, Optional
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Enum as SAEnum, ForeignKey, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPrimaryKeyMixin
from app.db.enums import ImportFileType, ImportStatus

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.inventory.models import Inventory
    from app.modules.organizations.models import Organization


class InventoryImport(UUIDPrimaryKeyMixin, Base):
    """Audit log and status of uploaded Excel/CSV inventory files."""

    __tablename__ = "inventory_imports"
    __table_args__ = (
        CheckConstraint("total_rows >= 0", name="ck_imports_total_non_negative"),
        CheckConstraint("imported_rows >= 0", name="ck_imports_imported_non_negative"),
        CheckConstraint("new_parts_created >= 0", name="ck_imports_new_parts_non_negative"),
        CheckConstraint("failed_rows >= 0", name="ck_imports_failed_non_negative"),
        Index("idx_imports_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    uploaded_by: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[ImportFileType] = mapped_column(
        SAEnum(ImportFileType, name="import_file_type_enum", native_enum=False, length=10),
        nullable=False,
    )
    status: Mapped[ImportStatus] = mapped_column(
        SAEnum(ImportStatus, name="import_status_enum", native_enum=False, length=30),
        nullable=False,
        default=ImportStatus.PROCESSING,
        server_default=ImportStatus.PROCESSING.value,
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    imported_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    new_parts_created: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    failed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_summary: Mapped[List[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped["Organization"] = relationship(back_populates="inventory_imports")
    uploader: Mapped["User"] = relationship(back_populates="uploaded_imports")
    inventory_items: Mapped[List["Inventory"]] = relationship(back_populates="import_job")
