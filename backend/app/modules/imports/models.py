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
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import (
    ImportFileType,
    ImportMatchStatus,
    ImportQuantityMode,
    ImportRowAction,
    ImportRowExecutionStatus,
    ImportRowValidationStatus,
    ImportStatus,
    ImportWorkflowStatus,
    PartCondition,
)

if TYPE_CHECKING:
    from app.modules.auth.models import User
    from app.modules.inventory.models import Inventory
    from app.modules.normalization.models import Part
    from app.modules.organizations.models import Organization


class InventoryImport(UUIDPrimaryKeyMixin, Base):
    """Audit log, staging metadata, and execution state of uploaded CSV/XLSX inventory files."""

    __tablename__ = "inventory_imports"
    __table_args__ = (
        CheckConstraint("total_rows >= 0", name="ck_imports_total_non_negative"),
        CheckConstraint("imported_rows >= 0", name="ck_imports_imported_non_negative"),
        CheckConstraint("new_parts_created >= 0", name="ck_imports_new_parts_non_negative"),
        CheckConstraint("failed_rows >= 0", name="ck_imports_failed_non_negative"),
        CheckConstraint("file_size_bytes >= 0", name="ck_imports_file_size_non_negative"),
        CheckConstraint("valid_rows >= 0", name="ck_imports_valid_non_negative"),
        CheckConstraint("warning_rows >= 0", name="ck_imports_warning_non_negative"),
        CheckConstraint("duplicate_rows >= 0", name="ck_imports_duplicate_non_negative"),
        CheckConstraint("manual_review_rows >= 0", name="ck_imports_manual_review_non_negative"),
        CheckConstraint("skipped_rows >= 0", name="ck_imports_skipped_non_negative"),
        Index("idx_imports_org_created", "organization_id", "created_at"),
        Index("idx_imports_org_workflow", "organization_id", "workflow_status", "created_at"),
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
    file_size_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    file_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[ImportStatus] = mapped_column(
        SAEnum(ImportStatus, name="import_status_enum", native_enum=False, length=30),
        nullable=False,
        default=ImportStatus.PROCESSING,
        server_default=ImportStatus.PROCESSING.value,
    )
    workflow_status: Mapped[ImportWorkflowStatus] = mapped_column(
        SAEnum(ImportWorkflowStatus, name="import_workflow_status_enum", native_enum=False, length=30),
        nullable=False,
        default=ImportWorkflowStatus.UPLOADED,
        server_default=ImportWorkflowStatus.UPLOADED.value,
    )
    quantity_mode: Mapped[ImportQuantityMode] = mapped_column(
        SAEnum(ImportQuantityMode, name="import_quantity_mode_enum", native_enum=False, length=20),
        nullable=False,
        default=ImportQuantityMode.REPLACE,
        server_default=ImportQuantityMode.REPLACE.value,
    )
    detected_headers: Mapped[List[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    column_mapping: Mapped[Dict[str, str]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    mapping_confidence: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    valid_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    warning_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    duplicate_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    manual_review_rows: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    skipped_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    imported_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    new_parts_created: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    failed_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_summary: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    approved_by: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_by: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    execution_idempotency_key: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(dtype_utc()),
        server_default=func.now(),
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped["Organization"] = relationship(back_populates="inventory_imports")
    uploader: Mapped["User"] = relationship(
        foreign_keys=[uploaded_by], back_populates="uploaded_imports"
    )
    inventory_items: Mapped[List["Inventory"]] = relationship(back_populates="import_job")
    rows: Mapped[List["InventoryImportRow"]] = relationship(
        back_populates="import_job",
        cascade="all, delete-orphan",
        order_by="InventoryImportRow.row_number",
    )


def dtype_utc():
    from datetime import timezone

    return timezone.utc


class InventoryImportRow(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Organization-scoped staging record for a single uploaded spreadsheet row."""

    __tablename__ = "inventory_import_rows"
    __table_args__ = (
        UniqueConstraint("import_id", "row_number", name="uq_import_rows_import_row_num"),
        CheckConstraint("row_number >= 1", name="ck_import_rows_row_num_positive"),
        CheckConstraint(
            "normalized_quantity IS NULL OR normalized_quantity >= 0",
            name="ck_import_rows_qty_non_negative",
        ),
        CheckConstraint(
            "unit_price IS NULL OR unit_price >= 0",
            name="ck_import_rows_price_non_negative",
        ),
        Index("idx_import_rows_import_status", "import_id", "validation_status"),
        Index("idx_import_rows_org_import", "organization_id", "import_id"),
        Index("idx_import_rows_matched_part", "matched_part_id"),
        Index("idx_import_rows_norm_pn", "import_id", "normalized_part_number"),
    )

    import_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory_imports.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_data: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    # Raw & normalized row fields (original values always preserved)
    raw_part_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    normalized_part_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    raw_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    normalized_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_manufacturer: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    normalized_manufacturer: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    raw_quantity: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    normalized_quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    raw_unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    normalized_unit: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    unit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, default="INR", server_default="INR"
    )
    condition: Mapped[Optional[PartCondition]] = mapped_column(
        SAEnum(PartCondition, name="part_condition_enum", native_enum=False, length=30),
        nullable=True,
    )
    warehouse_location: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    extracted_specs: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    normalization_provenance: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )

    # Validation & canonical part resolution
    validation_status: Mapped[ImportRowValidationStatus] = mapped_column(
        SAEnum(
            ImportRowValidationStatus,
            name="import_row_validation_status_enum",
            native_enum=False,
            length=30,
        ),
        nullable=False,
        default=ImportRowValidationStatus.PENDING,
        server_default=ImportRowValidationStatus.PENDING.value,
    )
    errors: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    warnings: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    match_status: Mapped[ImportMatchStatus] = mapped_column(
        SAEnum(ImportMatchStatus, name="import_match_status_enum", native_enum=False, length=30),
        nullable=False,
        default=ImportMatchStatus.UNPROCESSED,
        server_default=ImportMatchStatus.UNPROCESSED.value,
    )
    matched_part_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("parts.id", ondelete="SET NULL"),
        nullable=True,
    )
    match_candidates: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    match_explanation: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    create_new_part_approved: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    proposed_part_category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    # Review decision & execution audit
    action: Mapped[ImportRowAction] = mapped_column(
        SAEnum(ImportRowAction, name="import_row_action_enum", native_enum=False, length=20),
        nullable=False,
        default=ImportRowAction.PENDING,
        server_default=ImportRowAction.PENDING.value,
    )
    execution_status: Mapped[ImportRowExecutionStatus] = mapped_column(
        SAEnum(
            ImportRowExecutionStatus,
            name="import_row_execution_status_enum",
            native_enum=False,
            length=20,
        ),
        nullable=False,
        default=ImportRowExecutionStatus.PENDING,
        server_default=ImportRowExecutionStatus.PENDING.value,
    )
    target_inventory_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="SET NULL"),
        nullable=True,
    )
    resulting_inventory_id: Mapped[Optional[UUID]] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("inventory.id", ondelete="SET NULL"),
        nullable=True,
    )
    execution_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    import_job: Mapped["InventoryImport"] = relationship(back_populates="rows")
    matched_part: Mapped[Optional["Part"]] = relationship(foreign_keys=[matched_part_id])
