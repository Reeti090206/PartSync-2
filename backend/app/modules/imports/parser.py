"""Secure CSV and XLSX spreadsheet parser for organization-scoped inventory imports.

Enforces extension/content verification, file-size and row-count limits,
encoding detection, empty-row filtering, missing-header checks, and
duplicate-header detection while preserving raw cell strings intact.
"""

from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import zipfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from fastapi import status

from app.core.exceptions import AppException
from app.db.enums import ImportFileType

DEFAULT_MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
DEFAULT_MAX_ROWS = 5000
DEFAULT_MAX_COLUMNS = 100
DEFAULT_MAX_XLSX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB zip-bomb guard

_SUPPORTED_EXTENSIONS: Dict[str, ImportFileType] = {
    ".csv": ImportFileType.CSV,
    ".xlsx": ImportFileType.XLSX,
}


@dataclass(frozen=True)
class ParsedRow:
    """Single non-empty data row extracted from a CSV/XLSX spreadsheet."""

    row_number: int
    source_line_number: int
    raw_data: Dict[str, Optional[str]]


@dataclass(frozen=True)
class ParsedSpreadsheet:
    """Validated parse output preserving file metadata, headers, and raw cell dictionaries."""

    sanitized_filename: str
    file_type: ImportFileType
    file_size_bytes: int
    file_sha256: str
    headers: List[str]
    rows: List[ParsedRow]
    skipped_empty_rows: int = 0


def sanitize_filename(filename: Optional[str]) -> str:
    """Strip path components and unsafe characters from client-supplied filenames."""
    if not filename or not isinstance(filename, str):
        return "inventory_upload"
    base = os.path.basename(filename.replace("\\", "/")).strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not cleaned:
        return "inventory_upload"
    return cleaned[:255]


def detect_file_type(filename: Optional[str]) -> ImportFileType:
    """Validate allowed spreadsheet extension strictly (.csv or .xlsx)."""
    if not filename or not isinstance(filename, str):
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "UNSUPPORTED_FILE_TYPE",
            "Missing filename. Upload a .csv or .xlsx file.",
        )
    ext = os.path.splitext(filename.strip().lower())[1]
    file_type = _SUPPORTED_EXTENSIONS.get(ext)
    if file_type is None:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "UNSUPPORTED_FILE_TYPE",
            f"Unsupported file format '{ext or 'unknown'}'. Only .csv and .xlsx files are allowed.",
        )
    return file_type


def _stringify_cell(value: Any) -> Optional[str]:
    """Preserve exact string representations (including leading zeros) safely."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return format(value, "g")
    text = str(value).strip()
    return text if text != "" else None


def _validate_and_clean_headers(raw_headers: List[Any], max_columns: int) -> List[str]:
    """Ensure header row is non-empty, bounded, free of missing gaps inside active cols, and unique."""
    # Trim trailing empty cells caused by Excel formatting
    trimmed = list(raw_headers)
    while trimmed and _stringify_cell(trimmed[-1]) is None:
        trimmed.pop()

    if not trimmed:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MISSING_HEADERS",
            "Spreadsheet header row is empty. Ensure row 1 contains column headers.",
        )

    if len(trimmed) > max_columns:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "TOO_MANY_COLUMNS",
            f"Spreadsheet exceeds maximum allowed columns ({max_columns}).",
        )

    headers: List[str] = []
    seen_lower: Dict[str, str] = {}
    for idx, cell in enumerate(trimmed, start=1):
        col_name = _stringify_cell(cell)
        if col_name is None:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "MISSING_HEADERS",
                f"Header column {idx} is blank. All active columns must have a header name.",
            )
        normalized_key = re.sub(r"\s+", " ", col_name).strip().lower()
        if normalized_key in seen_lower:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "DUPLICATE_HEADERS",
                f"Duplicate column header detected: '{col_name}' conflicts with '{seen_lower[normalized_key]}'.",
                details={"duplicate_header": col_name},
            )
        seen_lower[normalized_key] = col_name
        headers.append(re.sub(r"\s+", " ", col_name).strip())

    return headers


def _decode_csv_bytes(content: bytes) -> str:
    """Reject binary masquerading files and decode CSV text across common encodings."""
    if content.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "UNSUPPORTED_FILE_TYPE",
            "File content appears to be an XLSX/ZIP archive, not a CSV file.",
        )
    if b"\x00" in content[:4096] and not content.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MALFORMED_FILE",
            "Invalid CSV content: binary bytes detected.",
        )

    for encoding in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            return text
        except UnicodeDecodeError:
            continue

    raise AppException(
        status.HTTP_400_BAD_REQUEST,
        "ENCODING_ERROR",
        "Unable to decode CSV file. Save the file as UTF-8 or Windows-1252 CSV.",
    )


def _sniff_csv_delimiter(sample: str) -> str:
    first_lines = "\n".join(sample.splitlines()[:5])
    try:
        dialect = csv.Sniffer().sniff(first_lines, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        return ","


def _parse_csv(
    content: bytes,
    max_rows: int,
    max_columns: int,
) -> Tuple[List[str], List[ParsedRow], int]:
    text = _decode_csv_bytes(content)
    if not text.strip():
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_FILE",
            "CSV file contains no data.",
        )

    delimiter = _sniff_csv_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        header_row = next(reader)
    except StopIteration as exc:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_FILE",
            "CSV file contains no header row.",
        ) from exc

    headers = _validate_and_clean_headers(header_row, max_columns=max_columns)
    parsed_rows: List[ParsedRow] = []
    skipped_empty = 0

    for line_num, raw_cells in enumerate(reader, start=2):
        values = [_stringify_cell(raw_cells[i]) if i < len(raw_cells) else None for i in range(len(headers))]
        # Ignore extra empty trailing cells; reject oversized malformed columns only if non-empty
        if len(raw_cells) > len(headers) and any(_stringify_cell(c) is not None for c in raw_cells[len(headers) :]):
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "MALFORMED_ROW",
                f"Row {line_num} has more values ({len(raw_cells)}) than header columns ({len(headers)}).",
                details={"row_number": line_num},
            )
        if all(val is None for val in values):
            skipped_empty += 1
            continue

        if len(parsed_rows) >= max_rows:
            raise AppException(
                status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                "ROW_LIMIT_EXCEEDED",
                f"Spreadsheet exceeds maximum allowed data rows ({max_rows}). Split into smaller batches.",
            )

        parsed_rows.append(
            ParsedRow(
                row_number=len(parsed_rows) + 1,
                source_line_number=line_num,
                raw_data=dict(zip(headers, values)),
            )
        )

    if not parsed_rows:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "NO_DATA_ROWS",
            "Spreadsheet contains headers but zero non-empty inventory rows.",
        )

    return headers, parsed_rows, skipped_empty


def _validate_xlsx_archive(content: bytes) -> None:
    if not content.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MALFORMED_FILE",
            "Uploaded .xlsx file is not a valid ZIP-based Excel workbook.",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > DEFAULT_MAX_XLSX_UNCOMPRESSED_BYTES:
                raise AppException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    "FILE_TOO_LARGE",
                    "Workbook uncompressed content exceeds safety limits.",
                )
    except zipfile.BadZipFile as exc:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MALFORMED_FILE",
            "Corrupt or invalid .xlsx archive.",
        ) from exc


def _parse_xlsx(
    content: bytes,
    max_rows: int,
    max_columns: int,
) -> Tuple[List[str], List[ParsedRow], int]:
    _validate_xlsx_archive(content)
    try:
        workbook = openpyxl.load_workbook(
            io.BytesIO(content),
            read_only=True,
            data_only=True,
        )
    except Exception as exc:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "MALFORMED_FILE",
            f"Failed to read Excel workbook: {exc}",
        ) from exc

    try:
        if not workbook.sheetnames:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "EMPTY_FILE",
                "Excel workbook contains no worksheets.",
            )
        sheet = workbook[workbook.sheetnames[0]]
        row_iter = sheet.iter_rows(values_only=True)
        try:
            header_tuple = next(row_iter)
        except StopIteration as exc:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "EMPTY_FILE",
                "Worksheet contains no header row.",
            ) from exc

        headers = _validate_and_clean_headers(list(header_tuple), max_columns=max_columns)
        parsed_rows: List[ParsedRow] = []
        skipped_empty = 0

        for line_num, row_cells in enumerate(row_iter, start=2):
            row_list = list(row_cells)
            values = [
                _stringify_cell(row_list[i]) if i < len(row_list) else None
                for i in range(len(headers))
            ]
            if len(row_list) > len(headers) and any(
                _stringify_cell(c) is not None for c in row_list[len(headers) :]
            ):
                raise AppException(
                    status.HTTP_400_BAD_REQUEST,
                    "MALFORMED_ROW",
                    f"Row {line_num} contains values beyond the last header column.",
                    details={"row_number": line_num},
                )
            if all(val is None for val in values):
                skipped_empty += 1
                continue

            if len(parsed_rows) >= max_rows:
                raise AppException(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    "ROW_LIMIT_EXCEEDED",
                    f"Spreadsheet exceeds maximum allowed data rows ({max_rows}). Split into smaller batches.",
                )

            parsed_rows.append(
                ParsedRow(
                    row_number=len(parsed_rows) + 1,
                    source_line_number=line_num,
                    raw_data=dict(zip(headers, values)),
                )
            )

        if not parsed_rows:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "NO_DATA_ROWS",
                "Worksheet contains headers but zero non-empty inventory rows.",
            )
        return headers, parsed_rows, skipped_empty
    finally:
        workbook.close()


def parse_inventory_file(
    filename: Optional[str],
    content: bytes,
    *,
    max_file_size_bytes: int = DEFAULT_MAX_FILE_SIZE_BYTES,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_columns: int = DEFAULT_MAX_COLUMNS,
) -> ParsedSpreadsheet:
    """Validate and parse an uploaded CSV or XLSX file safely in memory."""
    file_type = detect_file_type(filename)
    safe_name = sanitize_filename(filename)

    if not content:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_FILE",
            "Uploaded file is empty (0 bytes).",
        )

    size_bytes = len(content)
    if size_bytes > max_file_size_bytes:
        raise AppException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "FILE_TOO_LARGE",
            f"Uploaded file ({size_bytes} bytes) exceeds limit ({max_file_size_bytes} bytes).",
        )

    sha256 = hashlib.sha256(content).hexdigest()
    if file_type == ImportFileType.CSV:
        headers, rows, skipped = _parse_csv(content, max_rows=max_rows, max_columns=max_columns)
    else:
        headers, rows, skipped = _parse_xlsx(content, max_rows=max_rows, max_columns=max_columns)

    return ParsedSpreadsheet(
        sanitized_filename=safe_name,
        file_type=file_type,
        file_size_bytes=size_bytes,
        file_sha256=sha256,
        headers=headers,
        rows=rows,
        skipped_empty_rows=skipped,
    )
