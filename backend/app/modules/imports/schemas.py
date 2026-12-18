from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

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


class ImportColumnMappingUpdateRequest(BaseModel):
    """Manual column mapping override for an uploaded import job."""

    model_config = ConfigDict(extra="forbid")

    column_mapping: Dict[str, str]
    quantity_mode: Optional[ImportQuantityMode] = None


class ImportRowReviewRequest(BaseModel):
    """Manual review correction or canonical part selection for a single staging row."""

    model_config = ConfigDict(extra="forbid")

    action: Optional[ImportRowAction] = None
    matched_part_id: Optional[UUID] = None
    create_new_part: bool = False
    proposed_part_category: Optional[str] = Field(default=None, max_length=100)
    corrected_quantity: Optional[int] = Field(default=None, ge=0)
    corrected_unit_price: Optional[Decimal] = Field(default=None, ge=0)
    corrected_condition: Optional[PartCondition] = None
    corrected_warehouse_location: Optional[str] = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _validate_match_choice(self) -> "ImportRowReviewRequest":
        if self.matched_part_id is not None and self.create_new_part:
            raise ValueError("Cannot both select matched_part_id and approve create_new_part.")
        if self.action == ImportRowAction.ERROR:
            raise ValueError("Cannot manually assign action=ERROR.")
        return self


class ImportExecuteRequest(BaseModel):
    """Request options for executing an approved inventory import."""

    model_config = ConfigDict(extra="forbid")

    quantity_mode: Optional[ImportQuantityMode] = None
    idempotency_key: Optional[str] = Field(default=None, min_length=4, max_length=120)


class ImportJobSummary(BaseModel):
    """Summary & audit metadata for an InventoryImport job."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    uploaded_by: UUID
    file_name: str
    file_type: ImportFileType
    file_size_bytes: int
    file_sha256: Optional[str] = None
    status: ImportStatus
    workflow_status: ImportWorkflowStatus
    quantity_mode: ImportQuantityMode
    detected_headers: List[str]
    column_mapping: Dict[str, str]
    mapping_confidence: Dict[str, Any]
    total_rows: int
    valid_rows: int
    warning_rows: int
    duplicate_rows: int
    manual_review_rows: int
    skipped_rows: int
    imported_rows: int
    new_parts_created: int
    failed_rows: int
    error_summary: List[Dict[str, Any]]
    approved_by: Optional[UUID] = None
    approved_at: Optional[datetime] = None
    executed_by: Optional[UUID] = None
    execution_idempotency_key: Optional[str] = None
    is_synthetic: bool
    created_at: datetime
    completed_at: Optional[datetime] = None


class ImportRowPreview(BaseModel):
    """Detailed staging row returned in preview and review views."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    import_id: UUID
    row_number: int
    raw_data: Dict[str, Any]
    raw_part_number: Optional[str] = None
    normalized_part_number: Optional[str] = None
    raw_name: Optional[str] = None
    normalized_name: Optional[str] = None
    raw_manufacturer: Optional[str] = None
    normalized_manufacturer: Optional[str] = None
    category: Optional[str] = None
    raw_quantity: Optional[str] = None
    normalized_quantity: Optional[int] = None
    raw_unit: Optional[str] = None
    normalized_unit: Optional[str] = None
    unit_price: Optional[Decimal] = None
    currency: str
    condition: Optional[PartCondition] = None
    warehouse_location: Optional[str] = None
    extracted_specs: Dict[str, Any]
    normalization_provenance: Dict[str, Any]
    validation_status: ImportRowValidationStatus
    errors: List[Dict[str, Any]]
    warnings: List[Dict[str, Any]]
    match_status: ImportMatchStatus
    matched_part_id: Optional[UUID] = None
    match_candidates: List[Dict[str, Any]]
    match_explanation: Optional[str] = None
    create_new_part_approved: bool
    proposed_part_category: Optional[str] = None
    action: ImportRowAction
    execution_status: ImportRowExecutionStatus
    target_inventory_id: Optional[UUID] = None
    resulting_inventory_id: Optional[UUID] = None
    execution_error: Optional[str] = None
    expected_available_quantity: Optional[int] = None
    existing_available_quantity: Optional[int] = None
    existing_reserved_quantity: Optional[int] = None


class ImportExpectedChangesSummary(BaseModel):
    """Projected inventory impact before commit (read-only preview)."""

    expected_inserts: int
    expected_updates: int
    expected_skips: int
    expected_errors: int
    new_parts_to_create: int
    blocking_review_count: int
    ready_to_approve: bool


class ImportPreviewResponse(BaseModel):
    """Paginated import preview containing job status, mapping info, diff summary, and rows."""

    job: ImportJobSummary
    expected_changes: ImportExpectedChangesSummary
    missing_required_columns: List[str]
    uncertain_columns: List[str]
    items: List[ImportRowPreview]
    total: int
    page: int
    page_size: int
