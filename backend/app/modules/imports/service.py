"""Orchestration service for inventory spreadsheet upload, staging, preview, review, and execution."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, not_found
from app.core.rbac import ensure_org_access
from app.db.enums import (
    ImportMatchStatus,
    ImportQuantityMode,
    ImportRowAction,
    ImportRowExecutionStatus,
    ImportRowValidationStatus,
    ImportStatus,
    ImportWorkflowStatus,
    InventoryVerificationStatus,
    PartCondition,
    VerificationStatus,
)
from app.modules.auth.models import User
from app.modules.imports.mapper import (
    REQUIRED_IMPORT_FIELDS,
    NormalizedImportRowData,
    detect_column_mapping,
    normalize_import_row,
    validate_manual_column_mapping,
)
from app.modules.imports.matcher import create_canonical_part_safely, resolve_import_row_part
from app.modules.imports.models import InventoryImport, InventoryImportRow
from app.modules.imports.parser import parse_inventory_file
from app.modules.imports.schemas import (
    ImportColumnMappingUpdateRequest,
    ImportExecuteRequest,
    ImportExpectedChangesSummary,
    ImportJobSummary,
    ImportPreviewResponse,
    ImportRowPreview,
    ImportRowReviewRequest,
)
from app.modules.imports.validator import validate_normalized_rows
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part
from app.modules.organizations.models import Organization

_TERMINAL_OR_RUNNING_WORKFLOWS = {
    ImportWorkflowStatus.EXECUTING,
    ImportWorkflowStatus.COMPLETED,
    ImportWorkflowStatus.COMPLETED_WITH_ERRORS,
    ImportWorkflowStatus.CANCELLED,
}


def _get_job_for_org(
    db: Session,
    import_id: UUID,
    current_user: User,
) -> InventoryImport:
    job = db.execute(select(InventoryImport).where(InventoryImport.id == import_id)).scalar_one_or_none()
    if job is None:
        raise not_found("IMPORT_JOB_NOT_FOUND", "Inventory import job was not found.")
    ensure_org_access(current_user, job.organization_id, allow_network_admin=False)
    return job


def _load_job_rows(db: Session, import_id: UUID) -> List[InventoryImportRow]:
    return list(
        db.execute(
            select(InventoryImportRow)
            .where(InventoryImportRow.import_id == import_id)
            .order_by(InventoryImportRow.row_number.asc())
        )
        .scalars()
        .all()
    )


def _fetch_existing_inventory_map(
    db: Session,
    org_id: UUID,
    part_ids: List[UUID],
) -> Dict[Tuple[UUID, PartCondition], Inventory]:
    unique_ids = list(dict.fromkeys(part_ids))
    if not unique_ids:
        return {}
    rows = (
        db.execute(
            select(Inventory).where(
                Inventory.organization_id == org_id,
                Inventory.part_id.in_(unique_ids),
            )
        )
        .scalars()
        .all()
    )
    return {(inv.part_id, inv.condition): inv for inv in rows}


def _recompute_job_counters_and_summary(
    job: InventoryImport,
    rows: List[InventoryImportRow],
) -> None:
    valid_c = sum(1 for r in rows if r.validation_status == ImportRowValidationStatus.VALID)
    warn_c = sum(1 for r in rows if r.validation_status == ImportRowValidationStatus.WARNING)
    dup_c = sum(1 for r in rows if r.validation_status == ImportRowValidationStatus.DUPLICATE)
    review_c = sum(1 for r in rows if r.validation_status == ImportRowValidationStatus.MANUAL_REVIEW)
    inv_c = sum(1 for r in rows if r.validation_status == ImportRowValidationStatus.INVALID)
    skip_c = sum(1 for r in rows if r.action == ImportRowAction.SKIP)

    job.total_rows = len(rows)
    job.valid_rows = valid_c
    job.warning_rows = warn_c
    job.duplicate_rows = dup_c
    job.manual_review_rows = review_c
    job.skipped_rows = skip_c

    if job.workflow_status not in (
        ImportWorkflowStatus.EXECUTING,
        ImportWorkflowStatus.COMPLETED,
        ImportWorkflowStatus.COMPLETED_WITH_ERRORS,
    ):
        # Preview failure count tracks invalid + duplicate blocking rows
        job.failed_rows = inv_c + dup_c

    summary: List[Dict[str, Any]] = []
    for row in rows:
        if row.errors or row.execution_error:
            entry: Dict[str, Any] = {
                "row_number": row.row_number,
                "validation_status": row.validation_status.value,
                "errors": row.errors,
            }
            if row.execution_error:
                entry["execution_error"] = row.execution_error
            summary.append(entry)
            if len(summary) >= 100:
                break
    job.error_summary = summary


def _assign_projected_actions_and_dedup(
    db: Session,
    job: InventoryImport,
    rows: List[InventoryImportRow],
) -> None:
    """Detect duplicate resolved (part_id, condition) pairs and compute INSERT/UPDATE actions safely."""
    matched_ids = [r.matched_part_id for r in rows if r.matched_part_id is not None]
    existing_map = _fetch_existing_inventory_map(db, job.organization_id, matched_ids)
    seen_part_cond: Dict[Tuple[UUID, str], int] = {}

    for row in rows:
        if row.action == ImportRowAction.SKIP:
            row.target_inventory_id = None
            continue

        if row.validation_status in (ImportRowValidationStatus.INVALID, ImportRowValidationStatus.DUPLICATE):
            row.action = ImportRowAction.ERROR
            row.target_inventory_id = None
            continue

        if row.matched_part_id is not None:
            cond = row.condition or PartCondition.NEW
            pair_key = (row.matched_part_id, cond.value)
            if pair_key in seen_part_cond:
                first_row = seen_part_cond[pair_key]
                row.validation_status = ImportRowValidationStatus.DUPLICATE
                row.errors = list(row.errors) + [
                    {
                        "code": "DUPLICATE_RESOLVED_PART_IN_FILE",
                        "field": "part_number",
                        "message": f"Resolves to the same canonical part & condition as row {first_row}.",
                    }
                ]
                row.action = ImportRowAction.ERROR
                row.target_inventory_id = None
                continue
            seen_part_cond[pair_key] = row.row_number

            existing_inv = existing_map.get((row.matched_part_id, cond))
            if existing_inv is not None:
                qty_val = row.normalized_quantity or 0
                projected_qty = (
                    qty_val
                    if job.quantity_mode == ImportQuantityMode.REPLACE
                    else existing_inv.available_quantity + qty_val
                )
                # Preserve existing reservations strictly
                row_errors = [e for e in (row.errors or []) if e.get("code") != "BELOW_RESERVED_QUANTITY"]
                if projected_qty < existing_inv.reserved_quantity:
                    row_errors.append(
                        {
                            "code": "BELOW_RESERVED_QUANTITY",
                            "field": "quantity",
                            "message": (
                                f"Projected available quantity ({projected_qty}) is below existing "
                                f"reserved quantity ({existing_inv.reserved_quantity})."
                            ),
                        }
                    )
                    row.errors = row_errors
                    row.validation_status = ImportRowValidationStatus.INVALID
                    row.action = ImportRowAction.ERROR
                    row.target_inventory_id = existing_inv.id
                    continue
                row.errors = row_errors
                row.target_inventory_id = existing_inv.id
                row.action = ImportRowAction.UPDATE
            else:
                row.target_inventory_id = None
                row.action = ImportRowAction.INSERT

        elif row.create_new_part_approved:
            row.target_inventory_id = None
            row.action = ImportRowAction.INSERT
        else:
            row.target_inventory_id = None
            row.validation_status = ImportRowValidationStatus.MANUAL_REVIEW
            row.action = ImportRowAction.PENDING


def _run_pipeline_on_rows(
    db: Session,
    job: InventoryImport,
    rows: List[InventoryImportRow],
) -> None:
    """Normalize, validate, match canonical parts, and compute expected preview diff for all rows."""
    norm_rows: List[NormalizedImportRowData] = []
    for row in rows:
        norm = normalize_import_row(row.raw_data, job.column_mapping, row_number=row.row_number)
        norm_rows.append(norm)
        row.raw_part_number = norm.raw_part_number[:120] if norm.raw_part_number else None
        row.normalized_part_number = norm.normalized_part_number[:120] if norm.normalized_part_number else None
        row.raw_name = norm.raw_name
        row.normalized_name = norm.normalized_name
        row.raw_manufacturer = norm.raw_manufacturer[:120] if norm.raw_manufacturer else None
        row.normalized_manufacturer = (
            norm.normalized_manufacturer[:120] if norm.normalized_manufacturer else None
        )
        row.category = norm.category
        row.raw_quantity = norm.raw_quantity[:64] if norm.raw_quantity else None
        row.normalized_quantity = norm.normalized_quantity
        row.raw_unit = norm.raw_unit[:32] if norm.raw_unit else None
        row.normalized_unit = norm.normalized_unit[:32] if norm.normalized_unit else None
        row.unit_price = norm.unit_price
        row.currency = norm.currency
        row.condition = norm.condition
        row.warehouse_location = norm.warehouse_location
        row.extracted_specs = norm.extracted_specs
        row.normalization_provenance = norm.provenance
        row.updated_at = datetime.now(timezone.utc)

    validation = validate_normalized_rows(norm_rows)

    # Cache identical lookup signatures within a single upload to prevent redundant DB queries
    match_cache: Dict[Tuple[Optional[str], Optional[str], Optional[str]], Any] = {}

    for row in rows:
        outcome = validation.outcomes[row.row_number]
        row.errors = list(outcome.errors)
        row.warnings = list(outcome.warnings)
        row.validation_status = outcome.status
        row.action = ImportRowAction.PENDING
        row.create_new_part_approved = False

        if outcome.status in (ImportRowValidationStatus.INVALID, ImportRowValidationStatus.DUPLICATE):
            row.match_status = ImportMatchStatus.UNPROCESSED
            row.matched_part_id = None
            row.match_candidates = []
            row.match_explanation = "Row failed validation and was skipped from part matching."
            row.action = ImportRowAction.ERROR
            continue

        cache_key = (
            row.raw_part_number,
            row.raw_manufacturer,
            row.raw_name,
        )
        if cache_key not in match_cache:
            match_cache[cache_key] = resolve_import_row_part(
                db,
                raw_part_number=row.raw_part_number,
                raw_name=row.raw_name,
                raw_manufacturer=row.raw_manufacturer,
                category=row.category,
                caller_org_id=job.organization_id,
                extracted_specs=row.extracted_specs,
            )
        resolution = match_cache[cache_key]

        row.match_status = resolution.match_status
        row.matched_part_id = resolution.matched_part_id
        row.match_candidates = resolution.candidates
        row.match_explanation = resolution.explanation
        if resolution.requires_manual_review:
            row.validation_status = ImportRowValidationStatus.MANUAL_REVIEW

    _assign_projected_actions_and_dedup(db, job, rows)
    _recompute_job_counters_and_summary(job, rows)

    missing_req = [f for f in REQUIRED_IMPORT_FIELDS if f not in job.column_mapping]
    job.workflow_status = (
        ImportWorkflowStatus.UPLOADED if missing_req else ImportWorkflowStatus.PREVIEW_READY
    )
    job.approved_by = None
    job.approved_at = None


def upload_inventory_file(
    db: Session,
    *,
    filename: Optional[str],
    content: bytes,
    current_user: User,
    quantity_mode: ImportQuantityMode = ImportQuantityMode.REPLACE,
    is_synthetic: bool = False,
) -> InventoryImport:
    """Upload, parse, auto-map, and stage a supplier CSV/XLSX inventory file."""
    org = db.execute(
        select(Organization).where(Organization.id == current_user.organization_id)
    ).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Caller organization not found.")

    parsed = parse_inventory_file(filename, content)
    detection = detect_column_mapping(parsed.headers)

    now = datetime.now(timezone.utc)
    job = InventoryImport(
        id=uuid4(),
        organization_id=current_user.organization_id,
        uploaded_by=current_user.id,
        file_name=parsed.sanitized_filename,
        file_type=parsed.file_type,
        file_size_bytes=parsed.file_size_bytes,
        file_sha256=parsed.file_sha256,
        status=ImportStatus.PROCESSING,
        workflow_status=(
            ImportWorkflowStatus.UPLOADED
            if detection.missing_required_fields
            else ImportWorkflowStatus.MAPPED
        ),
        quantity_mode=quantity_mode,
        detected_headers=parsed.headers,
        column_mapping=detection.mapping,
        mapping_confidence={
            "scores": detection.confidence,
            "uncertain_fields": detection.uncertain_fields,
            "unmapped_headers": detection.unmapped_headers,
            "missing_required_fields": detection.missing_required_fields,
        },
        total_rows=len(parsed.rows),
        is_synthetic=is_synthetic or org.is_synthetic,
        created_at=now,
    )
    db.add(job)
    db.flush()

    staged_rows: List[InventoryImportRow] = []
    for parsed_row in parsed.rows:
        row_obj = InventoryImportRow(
            id=uuid4(),
            import_id=job.id,
            organization_id=current_user.organization_id,
            row_number=parsed_row.row_number,
            raw_data={
                **parsed_row.raw_data,
                "_source_line": parsed_row.source_line_number,
            },
            created_at=now,
            updated_at=now,
        )
        db.add(row_obj)
        staged_rows.append(row_obj)

    if not detection.missing_required_fields:
        _run_pipeline_on_rows(db, job, staged_rows)

    db.commit()
    db.refresh(job)
    return job


def update_column_mapping(
    db: Session,
    import_id: UUID,
    payload: ImportColumnMappingUpdateRequest,
    current_user: User,
) -> InventoryImport:
    """Apply manual column mappings and re-run normalization, validation, and matching preview."""
    job = _get_job_for_org(db, import_id, current_user)
    if job.workflow_status in _TERMINAL_OR_RUNNING_WORKFLOWS:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "IMPORT_ALREADY_FINALIZED",
            f"Cannot remap columns when import workflow status is {job.workflow_status.value}.",
        )

    cleaned_mapping = validate_manual_column_mapping(job.detected_headers, payload.column_mapping)
    missing_req = [f for f in REQUIRED_IMPORT_FIELDS if f not in cleaned_mapping]
    if missing_req:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MISSING_REQUIRED_COLUMNS",
            f"Required columns must be mapped: {', '.join(missing_req)}.",
            details={"missing_required_fields": missing_req},
        )

    job.column_mapping = cleaned_mapping
    used = set(cleaned_mapping.values())
    job.mapping_confidence = {
        "scores": {field: 1.0 for field in cleaned_mapping},
        "uncertain_fields": [],
        "unmapped_headers": [h for h in job.detected_headers if h not in used],
        "missing_required_fields": [],
    }
    if payload.quantity_mode is not None:
        job.quantity_mode = payload.quantity_mode

    rows = _load_job_rows(db, job.id)
    _run_pipeline_on_rows(db, job, rows)

    db.commit()
    db.refresh(job)
    return job


def review_import_row(
    db: Session,
    import_id: UUID,
    row_id: UUID,
    payload: ImportRowReviewRequest,
    current_user: User,
) -> InventoryImportRow:
    """Apply manual correction, match selection, skip, or new-part approval on a staging row."""
    job = _get_job_for_org(db, import_id, current_user)
    if job.workflow_status in _TERMINAL_OR_RUNNING_WORKFLOWS:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "IMPORT_ALREADY_FINALIZED",
            f"Cannot edit rows when import workflow status is {job.workflow_status.value}.",
        )

    row = db.execute(
        select(InventoryImportRow).where(
            InventoryImportRow.id == row_id,
            InventoryImportRow.import_id == job.id,
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("IMPORT_ROW_NOT_FOUND", "Import row was not found.")

    # Apply explicit field overrides without touching raw_data
    if payload.corrected_quantity is not None:
        row.normalized_quantity = payload.corrected_quantity
        qty_codes = {
            "MISSING_QUANTITY",
            "INVALID_QUANTITY",
            "NEGATIVE_QUANTITY",
            "NON_INTEGER_QUANTITY",
            "UNSUPPORTED_UNIT",
            "CONFLICTING_UNIT",
            "BELOW_RESERVED_QUANTITY",
        }
        row.errors = [e for e in (row.errors or []) if e.get("code") not in qty_codes]
        if not row.errors and row.validation_status == ImportRowValidationStatus.INVALID:
            row.validation_status = (
                ImportRowValidationStatus.WARNING if row.warnings else ImportRowValidationStatus.VALID
            )
    if payload.corrected_unit_price is not None:
        row.unit_price = payload.corrected_unit_price.quantize(Decimal("0.01"))
        row.errors = [
            e for e in (row.errors or []) if e.get("code") not in {"INVALID_PRICE", "NEGATIVE_PRICE"}
        ]
        if not row.errors and row.validation_status == ImportRowValidationStatus.INVALID:
            row.validation_status = (
                ImportRowValidationStatus.WARNING if row.warnings else ImportRowValidationStatus.VALID
            )
    if payload.corrected_condition is not None:
        row.condition = payload.corrected_condition
    if payload.corrected_warehouse_location is not None:
        row.warehouse_location = payload.corrected_warehouse_location.strip()[:120] or None

    if payload.action == ImportRowAction.SKIP:
        row.action = ImportRowAction.SKIP
        row.create_new_part_approved = False
        row.match_explanation = "Marked SKIP during manual review."
        if row.validation_status == ImportRowValidationStatus.MANUAL_REVIEW:
            row.validation_status = ImportRowValidationStatus.WARNING
    elif payload.matched_part_id is not None:
        target_part = db.execute(select(Part).where(Part.id == payload.matched_part_id)).scalar_one_or_none()
        if target_part is None:
            raise not_found("PART_NOT_FOUND", "Selected canonical part does not exist.")
        if row.validation_status in (ImportRowValidationStatus.INVALID, ImportRowValidationStatus.DUPLICATE):
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "ROW_HAS_VALIDATION_ERRORS",
                "Cannot confirm canonical match on a row with unresolved validation or duplicate errors.",
            )
        row.matched_part_id = target_part.id
        row.match_status = ImportMatchStatus.MANUAL_SELECTED
        row.create_new_part_approved = False
        row.match_explanation = f"Manually linked to canonical part '{target_part.canonical_part_number}'."
        row.action = ImportRowAction.PENDING
        row.validation_status = (
            ImportRowValidationStatus.WARNING if row.warnings else ImportRowValidationStatus.VALID
        )
    elif payload.create_new_part:
        if row.validation_status in (ImportRowValidationStatus.INVALID, ImportRowValidationStatus.DUPLICATE):
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "ROW_HAS_VALIDATION_ERRORS",
                "Cannot approve new canonical part creation on an invalid or duplicate row.",
            )
        row.matched_part_id = None
        row.match_status = ImportMatchStatus.CREATE_NEW_PART
        row.create_new_part_approved = True
        if payload.proposed_part_category:
            row.proposed_part_category = payload.proposed_part_category.strip()[:100]
            row.category = row.proposed_part_category
        row.match_explanation = "Approved explicit creation of new canonical Part upon execution."
        row.action = ImportRowAction.INSERT
        row.validation_status = (
            ImportRowValidationStatus.WARNING if row.warnings else ImportRowValidationStatus.VALID
        )

    row.updated_at = datetime.now(timezone.utc)
    all_rows = _load_job_rows(db, job.id)
    _assign_projected_actions_and_dedup(db, job, all_rows)
    _recompute_job_counters_and_summary(job, all_rows)

    missing_req = [f for f in REQUIRED_IMPORT_FIELDS if f not in job.column_mapping]
    if not missing_req:
        job.workflow_status = ImportWorkflowStatus.PREVIEW_READY
    job.approved_by = None
    job.approved_at = None

    db.commit()
    db.refresh(row)
    return row


def get_import_preview(
    db: Session,
    import_id: UUID,
    current_user: User,
    *,
    validation_status: Optional[ImportRowValidationStatus] = None,
    match_status: Optional[ImportMatchStatus] = None,
    page: int = 1,
    page_size: int = 50,
) -> ImportPreviewResponse:
    """Return read-only staged preview, projected inventory diffs, and paginated rows."""
    job = _get_job_for_org(db, import_id, current_user)
    all_rows = _load_job_rows(db, job.id)

    matched_ids = [r.matched_part_id for r in all_rows if r.matched_part_id is not None]
    existing_map = _fetch_existing_inventory_map(db, job.organization_id, matched_ids)

    filtered = [
        r
        for r in all_rows
        if (validation_status is None or r.validation_status == validation_status)
        and (match_status is None or r.match_status == match_status)
    ]
    total = len(filtered)
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, 100))
    page_rows = filtered[(safe_page - 1) * safe_size : safe_page * safe_size]

    preview_items: List[ImportRowPreview] = []
    for row in page_rows:
        item = ImportRowPreview.model_validate(row)
        cond = row.condition or PartCondition.NEW
        existing = (
            existing_map.get((row.matched_part_id, cond))
            if row.matched_part_id is not None
            else None
        )
        if existing is not None:
            item.existing_available_quantity = existing.available_quantity
            item.existing_reserved_quantity = existing.reserved_quantity
            if row.normalized_quantity is not None and row.action == ImportRowAction.UPDATE:
                item.expected_available_quantity = (
                    row.normalized_quantity
                    if job.quantity_mode == ImportQuantityMode.REPLACE
                    else existing.available_quantity + row.normalized_quantity
                )
        elif row.action == ImportRowAction.INSERT and row.normalized_quantity is not None:
            item.expected_available_quantity = row.normalized_quantity
        preview_items.append(item)

    expected_inserts = sum(1 for r in all_rows if r.action == ImportRowAction.INSERT)
    expected_updates = sum(1 for r in all_rows if r.action == ImportRowAction.UPDATE)
    expected_skips = sum(1 for r in all_rows if r.action == ImportRowAction.SKIP)
    expected_errors = sum(1 for r in all_rows if r.action == ImportRowAction.ERROR)
    new_parts = sum(1 for r in all_rows if r.create_new_part_approved and r.action == ImportRowAction.INSERT)
    blocking_review = sum(
        1 for r in all_rows if r.validation_status == ImportRowValidationStatus.MANUAL_REVIEW and r.action != ImportRowAction.SKIP
    )
    missing_req = [f for f in REQUIRED_IMPORT_FIELDS if f not in job.column_mapping]
    uncertain = list(job.mapping_confidence.get("uncertain_fields", []))

    expected_changes = ImportExpectedChangesSummary(
        expected_inserts=expected_inserts,
        expected_updates=expected_updates,
        expected_skips=expected_skips,
        expected_errors=expected_errors,
        new_parts_to_create=new_parts,
        blocking_review_count=blocking_review,
        ready_to_approve=(not missing_req and blocking_review == 0 and (expected_inserts + expected_updates) > 0),
    )

    return ImportPreviewResponse(
        job=ImportJobSummary.model_validate(job),
        expected_changes=expected_changes,
        missing_required_columns=missing_req,
        uncertain_columns=uncertain,
        items=preview_items,
        total=total,
        page=safe_page,
        page_size=safe_size,
    )


def approve_import_job(
    db: Session,
    import_id: UUID,
    current_user: User,
) -> InventoryImport:
    """Validate preview readiness and mark import job approved for execution."""
    job = _get_job_for_org(db, import_id, current_user)
    if job.workflow_status in _TERMINAL_OR_RUNNING_WORKFLOWS:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "IMPORT_ALREADY_FINALIZED",
            f"Import job is already in status {job.workflow_status.value}.",
        )

    missing_req = [f for f in REQUIRED_IMPORT_FIELDS if f not in job.column_mapping]
    if missing_req:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MISSING_REQUIRED_COLUMNS",
            f"Cannot approve import until required columns are mapped: {', '.join(missing_req)}.",
        )

    rows = _load_job_rows(db, job.id)
    unresolved = [
        r.row_number
        for r in rows
        if r.validation_status == ImportRowValidationStatus.MANUAL_REVIEW and r.action != ImportRowAction.SKIP
    ]
    if unresolved:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "UNRESOLVED_MANUAL_REVIEW",
            f"{len(unresolved)} row(s) still require manual part resolution or SKIP before approval.",
            details={"unresolved_rows": unresolved[:25]},
        )

    actionable = [r for r in rows if r.action in (ImportRowAction.INSERT, ImportRowAction.UPDATE)]
    if not actionable:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "NO_IMPORTABLE_ROWS",
            "No valid actionable rows remain to import after validation and skips.",
        )

    job.workflow_status = ImportWorkflowStatus.APPROVED
    job.approved_by = current_user.id
    job.approved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)
    return job


def _is_postgresql(db: Session) -> bool:
    bind = db.get_bind()
    return bool(bind is not None and bind.dialect.name == "postgresql")


def list_import_jobs(
    db: Session,
    current_user: User,
    *,
    workflow_status: Optional[ImportWorkflowStatus] = None,
    page: int = 1,
    page_size: int = 20,
) -> Tuple[List[InventoryImport], int]:
    """List inventory import jobs strictly scoped to the caller's organization."""
    stmt = select(InventoryImport).where(
        InventoryImport.organization_id == current_user.organization_id
    )
    if workflow_status is not None:
        stmt = stmt.where(InventoryImport.workflow_status == workflow_status)

    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    safe_page = max(1, page)
    safe_size = max(1, min(page_size, 100))
    items = (
        db.execute(
            stmt.order_by(InventoryImport.created_at.desc())
            .offset((safe_page - 1) * safe_size)
            .limit(safe_size)
        )
        .scalars()
        .all()
    )
    return list(items), int(total)


def get_import_job_detail(
    db: Session,
    import_id: UUID,
    current_user: User,
) -> InventoryImport:
    """Retrieve a single organization-scoped InventoryImport job."""
    return _get_job_for_org(db, import_id, current_user)


def cancel_import_job(
    db: Session,
    import_id: UUID,
    current_user: User,
) -> InventoryImport:
    """Cancel an unexecuted staged import job without touching inventory."""
    job = _get_job_for_org(db, import_id, current_user)
    if job.workflow_status in (
        ImportWorkflowStatus.EXECUTING,
        ImportWorkflowStatus.COMPLETED,
        ImportWorkflowStatus.COMPLETED_WITH_ERRORS,
    ):
        raise AppException(
            status.HTTP_409_CONFLICT,
            "IMPORT_ALREADY_FINALIZED",
            f"Cannot cancel import in status {job.workflow_status.value}.",
        )
    job.workflow_status = ImportWorkflowStatus.CANCELLED
    job.status = ImportStatus.FAILED
    job.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(job)
    return job


def execute_import_job(
    db: Session,
    import_id: UUID,
    current_user: User,
    payload: Optional[ImportExecuteRequest] = None,
) -> InventoryImport:
    """Execute an approved import transactionally with row savepoints and idempotency."""
    is_pg = _is_postgresql(db)
    job_stmt = select(InventoryImport).where(InventoryImport.id == import_id)
    if is_pg:
        job_stmt = job_stmt.with_for_update()

    job = db.execute(job_stmt).scalar_one_or_none()
    if job is None:
        raise not_found("IMPORT_JOB_NOT_FOUND", "Inventory import job was not found.")
    ensure_org_access(current_user, job.organization_id, allow_network_admin=False)

    req_key = payload.idempotency_key if payload else None

    if job.workflow_status == ImportWorkflowStatus.EXECUTING:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "IMPORT_ALREADY_EXECUTING",
            "This import job is currently executing in another request.",
        )

    if job.workflow_status in (
        ImportWorkflowStatus.COMPLETED,
        ImportWorkflowStatus.COMPLETED_WITH_ERRORS,
    ):
        if (
            req_key is not None
            and job.execution_idempotency_key is not None
            and req_key != job.execution_idempotency_key
        ):
            raise AppException(
                status.HTTP_409_CONFLICT,
                "IMPORT_ALREADY_EXECUTED",
                "Import job was already executed with a different idempotency key.",
            )
        # Idempotent replay: return previously completed job without touching stock again
        return job

    if job.workflow_status != ImportWorkflowStatus.APPROVED:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "IMPORT_NOT_APPROVED",
            f"Import job must be APPROVED before execution (current status: {job.workflow_status.value}).",
        )

    org = db.execute(
        select(Organization).where(Organization.id == job.organization_id)
    ).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Owning organization not found.")
    if org.verification_status != VerificationStatus.VERIFIED:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "ORG_NOT_VERIFIED",
            "Only verified organizations can commit imported inventory to the network.",
        )

    if payload and payload.quantity_mode is not None:
        job.quantity_mode = payload.quantity_mode

    job.workflow_status = ImportWorkflowStatus.EXECUTING
    job.execution_idempotency_key = req_key or job.execution_idempotency_key or str(uuid4())
    db.flush()

    rows = _load_job_rows(db, job.id)
    now = datetime.now(timezone.utc)
    imported_count = 0
    new_parts_count = 0
    failed_count = 0
    skipped_count = 0

    for row in rows:
        if row.execution_status == ImportRowExecutionStatus.APPLIED:
            imported_count += 1
            continue

        if row.action == ImportRowAction.SKIP:
            row.execution_status = ImportRowExecutionStatus.SKIPPED
            skipped_count += 1
            continue

        if (
            row.validation_status in (ImportRowValidationStatus.INVALID, ImportRowValidationStatus.DUPLICATE)
            or row.action == ImportRowAction.ERROR
        ):
            row.execution_status = ImportRowExecutionStatus.FAILED
            if not row.execution_error and row.errors:
                row.execution_error = row.errors[0].get("message", "Row validation failed.")
            failed_count += 1
            continue

        if row.normalized_quantity is None or not row.raw_name:
            row.execution_status = ImportRowExecutionStatus.FAILED
            row.execution_error = "Missing normalized quantity or product name."
            failed_count += 1
            continue

        try:
            with db.begin_nested():
                part_id = row.matched_part_id
                if part_id is None:
                    if not row.create_new_part_approved or not row.raw_part_number:
                        raise ValueError("No canonical part match or new-part approval on row.")
                    created_part, was_created = create_canonical_part_safely(
                        db,
                        raw_part_number=row.raw_part_number,
                        name=row.raw_name,
                        category=row.proposed_part_category or row.category,
                        manufacturer=row.raw_manufacturer,
                        description=row.raw_name,
                        specs=row.extracted_specs,
                        is_synthetic=job.is_synthetic,
                    )
                    part_id = created_part.id
                    row.matched_part_id = part_id
                    if was_created:
                        new_parts_count += 1

                cond = row.condition or PartCondition.NEW
                inv_stmt = select(Inventory).where(
                    Inventory.organization_id == job.organization_id,
                    Inventory.part_id == part_id,
                    Inventory.condition == cond,
                )
                if is_pg:
                    inv_stmt = inv_stmt.with_for_update()

                existing_inv = db.execute(inv_stmt).scalar_one_or_none()
                if existing_inv is not None:
                    projected_qty = (
                        row.normalized_quantity
                        if job.quantity_mode == ImportQuantityMode.REPLACE
                        else existing_inv.available_quantity + row.normalized_quantity
                    )
                    if projected_qty < existing_inv.reserved_quantity:
                        raise ValueError(
                            f"Projected available quantity ({projected_qty}) is below reserved quantity ({existing_inv.reserved_quantity})."
                        )
                    existing_inv.available_quantity = projected_qty
                    existing_inv.original_part_number = row.raw_part_number or existing_inv.original_part_number
                    existing_inv.original_name = row.raw_name
                    if row.unit_price is not None:
                        existing_inv.unit_price = row.unit_price
                        existing_inv.currency = row.currency
                    if row.warehouse_location is not None:
                        existing_inv.warehouse_location = row.warehouse_location
                    existing_inv.verification_status = InventoryVerificationStatus.VERIFIED
                    existing_inv.last_verified_at = now
                    existing_inv.import_id = job.id
                    existing_inv.updated_at = now
                    target_inv_id = existing_inv.id
                else:
                    new_inv = Inventory(
                        id=uuid4(),
                        organization_id=job.organization_id,
                        part_id=part_id,
                        original_part_number=row.raw_part_number,
                        original_name=row.raw_name,
                        condition=cond,
                        available_quantity=row.normalized_quantity,
                        reserved_quantity=0,
                        unit_price=row.unit_price,
                        currency=row.currency,
                        warehouse_location=row.warehouse_location,
                        verification_status=InventoryVerificationStatus.VERIFIED,
                        last_verified_at=now,
                        import_id=job.id,
                        is_synthetic=job.is_synthetic,
                        created_at=now,
                        updated_at=now,
                    )
                    db.add(new_inv)
                    db.flush()
                    target_inv_id = new_inv.id

                row.execution_status = ImportRowExecutionStatus.APPLIED
                row.resulting_inventory_id = target_inv_id
                row.execution_error = None
                imported_count += 1
        except Exception as exc:
            row.execution_status = ImportRowExecutionStatus.FAILED
            row.execution_error = str(exc)
            row.validation_status = ImportRowValidationStatus.INVALID
            row.errors = list(row.errors or []) + [
                {
                    "code": "EXECUTION_ROW_FAILED",
                    "field": "quantity",
                    "message": str(exc),
                }
            ]
            failed_count += 1

    job.imported_rows = imported_count
    job.new_parts_created = new_parts_count
    job.failed_rows = failed_count
    job.skipped_rows = skipped_count
    job.executed_by = current_user.id
    job.completed_at = now

    if imported_count == 0 and failed_count > 0:
        job.status = ImportStatus.FAILED
        job.workflow_status = ImportWorkflowStatus.FAILED
    elif failed_count > 0:
        job.status = ImportStatus.COMPLETED_WITH_ERRORS
        job.workflow_status = ImportWorkflowStatus.COMPLETED_WITH_ERRORS
    else:
        job.status = ImportStatus.COMPLETED
        job.workflow_status = ImportWorkflowStatus.COMPLETED

    _recompute_job_counters_and_summary(job, rows)
    db.commit()
    db.refresh(job)
    return job
