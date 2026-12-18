import io

import openpyxl
import pytest

from app.core.exceptions import AppException
from app.db.enums import ImportFileType
from app.modules.imports.parser import parse_inventory_file, sanitize_filename


def _make_xlsx_bytes(rows: list[list[object]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    return buf.getvalue()


def test_parse_csv_with_utf8_bom_leading_zeros_and_empty_rows() -> None:
    csv_bytes = (
        "\ufeffPart Number,Item Name,Manufacturer,Qty,Unit Price\r\n"
        "006205-2RS,Deep Groove Ball Bearing,SKF,8,410.50\r\n"
        ",,,,\r\n"
        "LC1D09,Contactor 24V,Schneider Electric,4,1250\r\n"
    ).encode("utf-8")

    parsed = parse_inventory_file("../../evil/path/stock upload (1).csv", csv_bytes)
    assert parsed.file_type == ImportFileType.CSV
    assert parsed.sanitized_filename == "stock_upload_1_.csv"
    assert parsed.headers == ["Part Number", "Item Name", "Manufacturer", "Qty", "Unit Price"]
    assert parsed.skipped_empty_rows == 1
    assert len(parsed.rows) == 2
    assert parsed.rows[0].row_number == 1
    assert parsed.rows[0].source_line_number == 2
    assert parsed.rows[0].raw_data["Part Number"] == "006205-2RS"
    assert parsed.rows[1].source_line_number == 4
    assert len(parsed.file_sha256) == 64


def test_parse_csv_cp1252_and_semicolon_delimiter() -> None:
    csv_bytes = "SKU;Description;Qty\nBRG-1;Bearing 25mm Ø;3\n".encode("cp1252")
    parsed = parse_inventory_file("euro_catalog.csv", csv_bytes)
    assert parsed.headers == ["SKU", "Description", "Qty"]
    assert parsed.rows[0].raw_data["Description"] == "Bearing 25mm Ø"


def test_parse_xlsx_preserves_values_and_skips_empty_rows() -> None:
    xlsx_bytes = _make_xlsx_bytes(
        [
            ["SKU", "Product Name", "Stock", "Rate"],
            ["6205-2RS", "Ball Bearing 25x52x15", 12, 395.0],
            [None, None, None, None],
            ["004410", "Oil Seal", 5, None],
        ]
    )
    parsed = parse_inventory_file("warehouse.xlsx", xlsx_bytes)
    assert parsed.file_type == ImportFileType.XLSX
    assert parsed.headers == ["SKU", "Product Name", "Stock", "Rate"]
    assert parsed.skipped_empty_rows == 1
    assert len(parsed.rows) == 2
    assert parsed.rows[0].raw_data["Stock"] == "12"
    assert parsed.rows[1].raw_data["SKU"] == "004410"


def test_parser_rejects_invalid_extensions_spoofed_content_and_limits() -> None:
    with pytest.raises(AppException) as bad_ext:
        parse_inventory_file("payload.exe", b"hello")
    assert bad_ext.value.status_code == 400
    assert bad_ext.value.detail["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    # Binary ZIP disguised as .csv
    xlsx_bytes = _make_xlsx_bytes([["SKU", "Qty"], ["A1", 1]])
    with pytest.raises(AppException) as spoof_csv:
        parse_inventory_file("fake.csv", xlsx_bytes)
    assert spoof_csv.value.detail["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    # Plain CSV disguised as .xlsx
    with pytest.raises(AppException) as spoof_xlsx:
        parse_inventory_file("fake.xlsx", b"SKU,Qty\nA1,1\n")
    assert spoof_xlsx.value.detail["error"]["code"] == "MALFORMED_FILE"

    # File size & row limits
    with pytest.raises(AppException) as too_big:
        parse_inventory_file("big.csv", b"a" * 200, max_file_size_bytes=50)
    assert too_big.value.status_code == 413

    with pytest.raises(AppException) as too_many_rows:
        parse_inventory_file("rows.csv", b"SKU,Qty\nA1,1\nA2,2\nA3,3\n", max_rows=2)
    assert too_many_rows.value.status_code == 413


def test_parser_rejects_missing_headers_duplicate_headers_and_empty_data() -> None:
    with pytest.raises(AppException) as dup_hdr:
        parse_inventory_file("dup.csv", b"Part Number,part number,Qty\nA1,A2,5\n")
    assert dup_hdr.value.detail["error"]["code"] == "DUPLICATE_HEADERS"

    with pytest.raises(AppException) as blank_hdr:
        parse_inventory_file("blank.csv", b"Part Number,,Qty\nA1,Desc,5\n")
    assert blank_hdr.value.detail["error"]["code"] == "MISSING_HEADERS"

    with pytest.raises(AppException) as no_rows:
        parse_inventory_file("empty_rows.csv", b"SKU,Qty\n   ,  \n")
    assert no_rows.value.detail["error"]["code"] == "NO_DATA_ROWS"

    assert sanitize_filename("../../../etc/passwd") == "passwd"
    assert sanitize_filename("") == "inventory_upload"
