from decimal import Decimal

import pytest

from app.core.exceptions import AppException
from app.db.enums import PartCondition
from app.modules.imports.mapper import (
    detect_column_mapping,
    normalize_import_row,
    validate_manual_column_mapping,
)


def test_detect_column_mapping_various_supplier_headers() -> None:
    headers = [
        "OEM Number",
        "Item Name",
        "Long Description",
        "Make",
        "On Hand",
        "UOM",
        "Rate",
        "Grade",
        "Bin",
        "Custom Notes Field",
    ]
    detected = detect_column_mapping(headers)
    assert detected.missing_required_fields == []
    assert detected.mapping["part_number"] == "OEM Number"
    assert detected.mapping["name"] == "Item Name"
    assert detected.mapping["description"] == "Long Description"
    assert detected.mapping["manufacturer"] == "Make"
    assert detected.mapping["quantity"] == "On Hand"
    assert detected.mapping["unit"] == "UOM"
    assert detected.mapping["unit_price"] == "Rate"
    assert detected.mapping["condition"] == "Grade"
    assert detected.mapping["warehouse_location"] == "Bin"
    assert "Custom Notes Field" in detected.unmapped_headers


def test_manual_column_mapping_validation_prevents_conflicts() -> None:
    headers = ["SKU", "Title", "Stock"]
    clean = validate_manual_column_mapping(
        headers,
        {"part_number": "SKU", "name": "Title", "quantity": "Stock"},
    )
    assert clean == {"part_number": "SKU", "name": "Title", "quantity": "Stock"}

    with pytest.raises(AppException) as dup_src:
        validate_manual_column_mapping(headers, {"part_number": "SKU", "name": "SKU"})
    assert dup_src.value.detail["error"]["code"] == "INVALID_COLUMN_MAPPING"

    with pytest.raises(AppException) as bad_hdr:
        validate_manual_column_mapping(headers, {"part_number": "NonExistent"})
    assert bad_hdr.value.detail["error"]["code"] == "INVALID_COLUMN_MAPPING"


def test_normalize_import_row_preserves_originals_and_normalizes_units() -> None:
    mapping = {
        "part_number": "SKU",
        "name": "Product Name",
        "manufacturer": "Brand",
        "quantity": "Qty",
        "unit": "UOM",
        "unit_price": "Price",
        "condition": "Condition",
    }
    row = normalize_import_row(
        {
            "SKU": "  skf 6205 2rs ",
            "Product Name": "Deep Groove Ball Bearing 25x52x15mm",
            "Brand": "  skf  ",
            "Qty": "2",
            "UOM": "dozen",
            "Price": "₹ 1,250.50",
            "Condition": "Surplus",
        },
        mapping,
        row_number=1,
    )
    assert row.raw_part_number == "skf 6205 2rs"
    assert row.normalized_part_number == "SKF-6205-2RS"
    assert row.normalized_manufacturer == "SKF"
    assert row.raw_quantity == "2"
    assert row.raw_unit == "dozen"
    assert row.normalized_quantity == 24
    assert row.normalized_unit == "PCS"
    assert row.unit_price == Decimal("1250.50")
    assert row.currency == "INR"
    assert row.condition == PartCondition.SURPLUS_UNUSED
    assert row.extracted_specs["bore_mm"] == 25.0
    assert row.extracted_specs["od_mm"] == 52.0
    assert row.parse_issues == []


def test_normalize_row_never_silently_discards_fractional_or_unsupported_units() -> None:
    mapping = {"part_number": "PN", "name": "Desc", "quantity": "Qty", "unit": "Unit"}

    frac = normalize_import_row({"PN": "CBL-1", "Desc": "Power Cable", "Qty": "5.5", "Unit": "pcs"}, mapping, row_number=1)
    assert frac.normalized_quantity is None
    assert frac.raw_quantity == "5.5"
    assert any(i["code"] == "NON_INTEGER_QUANTITY" for i in frac.parse_issues)

    weight = normalize_import_row({"PN": "GRS-1", "Desc": "Bearing Grease", "Qty": "10", "Unit": "kg"}, mapping, row_number=2)
    assert weight.normalized_quantity is None
    assert weight.raw_unit == "kg"
    assert any(i["code"] == "UNSUPPORTED_UNIT" for i in weight.parse_issues)
