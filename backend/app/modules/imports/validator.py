"""Row-level validation and error/warning classification for inventory imports."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from app.db.enums import ImportRowValidationStatus, PartCondition
from app.modules.imports.mapper import NormalizedImportRowData


@dataclass
class RowValidationOutcome:
    """Validation status, structured errors, warnings, and duplicate pointer for one row."""

    row_number: int
    status: ImportRowValidationStatus
    errors: List[Dict[str, str]] = field(default_factory=list)
    warnings: List[Dict[str, str]] = field(default_factory=list)
    duplicate_of_row: Optional[int] = None


@dataclass
class BatchValidationSummary:
    """Aggregate counts and per-row outcomes for a validated spreadsheet batch."""

    outcomes: Dict[int, RowValidationOutcome]
    valid_count: int
    warning_count: int
    invalid_count: int
    duplicate_count: int
    manual_review_count: int
    error_summary: List[Dict[str, object]]


def validate_normalized_rows(
    rows: List[NormalizedImportRowData],
    *,
    max_error_summary_items: int = 100,
) -> BatchValidationSummary:
    """Validate normalized rows independently so one invalid row never corrupts others."""
    outcomes: Dict[int, RowValidationOutcome] = {}
    seen_identities: Dict[Tuple[str, str, str], int] = {}

    for row in rows:
        errors: List[Dict[str, str]] = list(row.parse_issues)
        warnings: List[Dict[str, str]] = []
        duplicate_of: Optional[int] = None

        # 1. Required fields & formatting
        if not row.raw_part_number:
            errors.append(
                {
                    "code": "MISSING_PART_NUMBER",
                    "field": "part_number",
                    "message": "Part number is required.",
                }
            )
        elif len(row.raw_part_number) > 120:
            errors.append(
                {
                    "code": "PART_NUMBER_TOO_LONG",
                    "field": "part_number",
                    "message": "Part number exceeds 120 characters.",
                }
            )
        elif row.normalized_part_number is None or not re.search(r"[A-Z0-9]", row.normalized_part_number):
            errors.append(
                {
                    "code": "INVALID_PART_NUMBER",
                    "field": "part_number",
                    "message": f"Part number '{row.raw_part_number}' contains no valid alphanumeric identifier.",
                }
            )

        if not row.raw_name or len(row.raw_name.strip()) < 2:
            errors.append(
                {
                    "code": "MISSING_PRODUCT_NAME",
                    "field": "name",
                    "message": "Product name or description (at least 2 characters) is required.",
                }
            )

        # Avoid duplicating MISSING_QUANTITY if parse_issues already flagged it
        has_qty_issue = any(e.get("field") in ("quantity", "unit") for e in errors)
        if row.normalized_quantity is None and not has_qty_issue:
            errors.append(
                {
                    "code": "MISSING_QUANTITY",
                    "field": "quantity",
                    "message": "A valid whole-number stock quantity is required.",
                }
            )

        # 2. Helpful warnings (non-blocking)
        if row.normalized_quantity == 0 and not has_qty_issue:
            warnings.append(
                {
                    "code": "ZERO_QUANTITY",
                    "field": "quantity",
                    "message": "Quantity is 0; item will be listed with zero available stock.",
                }
            )
        if row.unit_price is None and not any(e.get("field") == "unit_price" for e in errors):
            warnings.append(
                {
                    "code": "MISSING_PRICE",
                    "field": "unit_price",
                    "message": "Unit price was omitted; listing will be imported without a price.",
                }
            )
        if not row.normalized_manufacturer:
            warnings.append(
                {
                    "code": "MISSING_MANUFACTURER",
                    "field": "manufacturer",
                    "message": "Manufacturer/brand not supplied; matching relies on part number and description.",
                }
            )
        if row.extracted_specs.get("ambiguous_values"):
            warnings.append(
                {
                    "code": "AMBIGUOUS_SPECIFICATIONS",
                    "field": "description",
                    "message": "Ambiguous measurements detected in description; review specs before creating a new part.",
                }
            )

        # 3. Duplicate row detection within the same batch
        cond_key = (row.condition or PartCondition.NEW).value
        if not errors and row.normalized_part_number is not None:
            dedup_key = (
                row.normalized_part_number,
                row.normalized_manufacturer or "",
                cond_key,
            )
            if dedup_key in seen_identities:
                duplicate_of = seen_identities[dedup_key]
                errors.append(
                    {
                        "code": "DUPLICATE_ROW_IN_FILE",
                        "field": "part_number",
                        "message": (
                            f"Duplicate entry matching row {duplicate_of} "
                            f"({row.normalized_part_number}, condition {cond_key})."
                        ),
                    }
                )
            else:
                seen_identities[dedup_key] = row.row_number

        # 4. Classify final validation status
        if duplicate_of is not None:
            row_status = ImportRowValidationStatus.DUPLICATE
        elif errors:
            row_status = ImportRowValidationStatus.INVALID
        elif warnings:
            row_status = ImportRowValidationStatus.WARNING
        else:
            row_status = ImportRowValidationStatus.VALID

        outcomes[row.row_number] = RowValidationOutcome(
            row_number=row.row_number,
            status=row_status,
            errors=errors,
            warnings=warnings,
            duplicate_of_row=duplicate_of,
        )

    valid_count = sum(1 for o in outcomes.values() if o.status == ImportRowValidationStatus.VALID)
    warning_count = sum(1 for o in outcomes.values() if o.status == ImportRowValidationStatus.WARNING)
    invalid_count = sum(1 for o in outcomes.values() if o.status == ImportRowValidationStatus.INVALID)
    duplicate_count = sum(1 for o in outcomes.values() if o.status == ImportRowValidationStatus.DUPLICATE)
    manual_review_count = sum(
        1 for o in outcomes.values() if o.status == ImportRowValidationStatus.MANUAL_REVIEW
    )

    error_summary: List[Dict[str, object]] = []
    for row_num in sorted(outcomes.keys()):
        outcome = outcomes[row_num]
        if outcome.errors:
            error_summary.append(
                {
                    "row_number": row_num,
                    "status": outcome.status.value,
                    "errors": outcome.errors,
                }
            )
            if len(error_summary) >= max_error_summary_items:
                break

    return BatchValidationSummary(
        outcomes=outcomes,
        valid_count=valid_count,
        warning_count=warning_count,
        invalid_count=invalid_count,
        duplicate_count=duplicate_count,
        manual_review_count=manual_review_count,
        error_summary=error_summary,
    )
