import json
from typing import Dict, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.pagination import PaginatedResponse
from app.db.enums import (
    ImportMatchStatus,
    ImportQuantityMode,
    ImportRowValidationStatus,
    ImportWorkflowStatus,
)
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.imports import service
from app.modules.imports.parser import DEFAULT_MAX_FILE_SIZE_BYTES
from app.modules.imports.schemas import (
    ImportColumnMappingUpdateRequest,
    ImportExecuteRequest,
    ImportJobSummary,
    ImportPreviewResponse,
    ImportRowPreview,
    ImportRowReviewRequest,
)

router = APIRouter(tags=["Inventory Imports"])

_SAMPLE_TEMPLATE_CSV = (
    "Part Number,Product Name,Manufacturer,Category,Quantity,Unit,Unit Price,Currency,Condition,Warehouse Location\r\n"
    "6205-2RS,Deep Groove Ball Bearing 25x52x15mm,SKF,Bearings,10,pcs,410.00,INR,New,Aisle 1 Rack A\r\n"
    "6205-ZZ,Deep Groove Ball Bearing 25x52x15mm Shielded,FAG,Bearings,6,pcs,365.00,INR,Surplus,Aisle 1 Rack B\r\n"
)


async def _read_bounded_upload(upload: UploadFile, max_bytes: int) -> bytes:
    """Read multipart upload in chunks so oversized payloads fail cleanly without buffering unbounded RAM."""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise AppException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "FILE_TOO_LARGE",
                f"Uploaded file exceeds maximum allowed size ({max_bytes} bytes).",
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.get(
    "/api/imports/template",
    summary="Download sample CSV inventory import template",
)
@router.get(
    "/api/v1/imports/template",
    summary="Download sample CSV inventory import template (v1)",
)
def download_import_template(
    _current_user: User = Depends(get_current_user),
) -> Response:
    return Response(
        content=_SAMPLE_TEMPLATE_CSV,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="partsync_inventory_template.csv"'
        },
    )


@router.post(
    "/api/imports/upload",
    response_model=ImportJobSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a CSV/XLSX inventory spreadsheet and stage rows for preview",
)
@router.post(
    "/api/v1/imports/upload",
    response_model=ImportJobSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a CSV/XLSX inventory spreadsheet and stage rows for preview (v1)",
)
async def upload_inventory_import(
    file: UploadFile = File(...),
    quantity_mode: ImportQuantityMode = Form(default=ImportQuantityMode.REPLACE),
    column_mapping: Optional[str] = Form(default=None),
    is_synthetic: bool = Form(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportJobSummary:
    content = await _read_bounded_upload(file, DEFAULT_MAX_FILE_SIZE_BYTES)
    parsed_mapping: Optional[Dict[str, str]] = None
    if column_mapping and column_mapping.strip():
        try:
            raw_obj = json.loads(column_mapping)
        except json.JSONDecodeError as exc:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_COLUMN_MAPPING",
                "column_mapping must be a valid JSON object mapping canonical fields to headers.",
            ) from exc
        if not isinstance(raw_obj, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in raw_obj.items()
        ):
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_COLUMN_MAPPING",
                "column_mapping must map string field names to string header names.",
            )
        parsed_mapping = raw_obj

    job = service.upload_inventory_file(
        db,
        filename=file.filename,
        content=content,
        current_user=current_user,
        quantity_mode=quantity_mode,
        is_synthetic=is_synthetic,
    )
    if parsed_mapping is not None:
        job = service.update_column_mapping(
            db,
            job.id,
            ImportColumnMappingUpdateRequest(
                column_mapping=parsed_mapping,
                quantity_mode=quantity_mode,
            ),
            current_user,
        )
    return ImportJobSummary.model_validate(job)


@router.get(
    "/api/imports",
    response_model=PaginatedResponse[ImportJobSummary],
    summary="List organization-scoped inventory import jobs",
)
@router.get(
    "/api/v1/imports",
    response_model=PaginatedResponse[ImportJobSummary],
    summary="List organization-scoped inventory import jobs (v1)",
)
def list_imports(
    workflow_status: Optional[ImportWorkflowStatus] = Query(default=None),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[ImportJobSummary]:
    items, total = service.list_import_jobs(
        db,
        current_user,
        workflow_status=workflow_status,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[ImportJobSummary.model_validate(i) for i in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/imports/{import_id}",
    response_model=ImportJobSummary,
    summary="Get status and audit summary for an organization-scoped import job",
)
@router.get(
    "/api/v1/imports/{import_id}",
    response_model=ImportJobSummary,
    summary="Get status and audit summary for an organization-scoped import job (v1)",
)
def get_import_job(
    import_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportJobSummary:
    job = service.get_import_job_detail(db, import_id, current_user)
    return ImportJobSummary.model_validate(job)


@router.put(
    "/api/imports/{import_id}/mapping",
    response_model=ImportJobSummary,
    summary="Apply manual column mapping and re-run normalization, validation, and matching",
)
@router.put(
    "/api/v1/imports/{import_id}/mapping",
    response_model=ImportJobSummary,
    summary="Apply manual column mapping and re-run normalization, validation, and matching (v1)",
)
def update_import_mapping(
    import_id: UUID,
    payload: ImportColumnMappingUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportJobSummary:
    job = service.update_column_mapping(db, import_id, payload, current_user)
    return ImportJobSummary.model_validate(job)


@router.get(
    "/api/imports/{import_id}/preview",
    response_model=ImportPreviewResponse,
    summary="Preview staged rows, canonical matches, warnings, errors, and expected stock changes",
)
@router.get(
    "/api/v1/imports/{import_id}/preview",
    response_model=ImportPreviewResponse,
    summary="Preview staged rows, canonical matches, warnings, errors, and expected stock changes (v1)",
)
def preview_import(
    import_id: UUID,
    validation_status: Optional[ImportRowValidationStatus] = Query(default=None),
    match_status: Optional[ImportMatchStatus] = Query(default=None),
    page: int = Query(default=1, ge=1, le=1000),
    page_size: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportPreviewResponse:
    return service.get_import_preview(
        db,
        import_id,
        current_user,
        validation_status=validation_status,
        match_status=match_status,
        page=page,
        page_size=page_size,
    )


@router.patch(
    "/api/imports/{import_id}/rows/{row_id}",
    response_model=ImportRowPreview,
    summary="Review or override a single staged import row (match selection, quantity, or skip)",
)
@router.patch(
    "/api/v1/imports/{import_id}/rows/{row_id}",
    response_model=ImportRowPreview,
    summary="Review or override a single staged import row (match selection, quantity, or skip) (v1)",
)
def review_row(
    import_id: UUID,
    row_id: UUID,
    payload: ImportRowReviewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportRowPreview:
    row = service.review_import_row(db, import_id, row_id, payload, current_user)
    return ImportRowPreview.model_validate(row)


@router.post(
    "/api/imports/{import_id}/approve",
    response_model=ImportJobSummary,
    summary="Approve a reviewed import preview prior to execution",
)
@router.post(
    "/api/v1/imports/{import_id}/approve",
    response_model=ImportJobSummary,
    summary="Approve a reviewed import preview prior to execution (v1)",
)
def approve_import(
    import_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportJobSummary:
    job = service.approve_import_job(db, import_id, current_user)
    return ImportJobSummary.model_validate(job)


@router.post(
    "/api/imports/{import_id}/execute",
    response_model=ImportJobSummary,
    summary="Execute an approved inventory import idempotently inside a transaction",
)
@router.post(
    "/api/v1/imports/{import_id}/execute",
    response_model=ImportJobSummary,
    summary="Execute an approved inventory import idempotently inside a transaction (v1)",
)
def execute_import(
    import_id: UUID,
    payload: Optional[ImportExecuteRequest] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportJobSummary:
    job = service.execute_import_job(db, import_id, current_user, payload=payload)
    return ImportJobSummary.model_validate(job)


@router.post(
    "/api/imports/{import_id}/cancel",
    response_model=ImportJobSummary,
    summary="Cancel an unexecuted import job",
)
@router.post(
    "/api/v1/imports/{import_id}/cancel",
    response_model=ImportJobSummary,
    summary="Cancel an unexecuted import job (v1)",
)
def cancel_import(
    import_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ImportJobSummary:
    job = service.cancel_import_job(db, import_id, current_user)
    return ImportJobSummary.model_validate(job)
