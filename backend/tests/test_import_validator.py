from app.db.enums import ImportRowValidationStatus
from app.modules.imports.mapper import normalize_import_row
from app.modules.imports.validator import validate_normalized_rows


def test_validator_isolates_invalid_rows_and_keeps_valid_rows_clean() -> None:
    mapping = {
        "part_number": "SKU",
        "name": "Name",
        "manufacturer": "Brand",
        "quantity": "Qty",
        "unit": "UOM",
        "unit_price": "Price",
        "condition": "Condition",
    }
    raw_rows = [
        # Row 1: Completely valid
        {"SKU": "6205-2RS", "Name": "Ball Bearing 6205-2RS 25x52x15mm", "Brand": "SKF", "Qty": "8", "UOM": "pcs", "Price": "410", "Condition": "New"},
        # Row 2: Missing part number -> INVALID
        {"SKU": "", "Name": "Orphan Item", "Brand": "SKF", "Qty": "5", "UOM": "pcs", "Price": "100", "Condition": "New"},
        # Row 3: Negative quantity + negative price -> INVALID
        {"SKU": "6206-2RS", "Name": "Ball Bearing 6206", "Brand": "SKF", "Qty": "-2", "UOM": "pcs", "Price": "-50", "Condition": "New"},
        # Row 4: Unsupported weight unit -> INVALID
        {"SKU": "GRS-01", "Name": "Bearing Grease", "Brand": "SKF", "Qty": "5", "UOM": "kg", "Price": "500", "Condition": "New"},
        # Row 5: Missing manufacturer + missing price -> WARNING (still importable)
        {"SKU": "6207-2RS", "Name": "Ball Bearing 6207", "Brand": "", "Qty": "3", "UOM": "pcs", "Price": "", "Condition": "New"},
        # Row 6: Duplicate normalized identity of Row 1 -> DUPLICATE
        {"SKU": " 6205 2rs ", "Name": "Deep Groove Bearing", "Brand": "SKF", "Qty": "4", "UOM": "pcs", "Price": "415", "Condition": "New"},
    ]
    normalized = [normalize_import_row(r, mapping, row_number=i) for i, r in enumerate(raw_rows, start=1)]
    summary = validate_normalized_rows(normalized)

    assert summary.outcomes[1].status == ImportRowValidationStatus.VALID
    assert summary.outcomes[2].status == ImportRowValidationStatus.INVALID
    assert any(e["code"] == "MISSING_PART_NUMBER" for e in summary.outcomes[2].errors)

    assert summary.outcomes[3].status == ImportRowValidationStatus.INVALID
    codes_3 = {e["code"] for e in summary.outcomes[3].errors}
    assert {"NEGATIVE_QUANTITY", "NEGATIVE_PRICE"}.issubset(codes_3)

    assert summary.outcomes[4].status == ImportRowValidationStatus.INVALID
    assert any(e["code"] == "UNSUPPORTED_UNIT" for e in summary.outcomes[4].errors)

    assert summary.outcomes[5].status == ImportRowValidationStatus.WARNING
    warn_5 = {w["code"] for w in summary.outcomes[5].warnings}
    assert {"MISSING_MANUFACTURER", "MISSING_PRICE"}.issubset(warn_5)

    assert summary.outcomes[6].status == ImportRowValidationStatus.DUPLICATE
    assert summary.outcomes[6].duplicate_of_row == 1

    assert summary.valid_count == 1
    assert summary.warning_count == 1
    assert summary.invalid_count == 3
    assert summary.duplicate_count == 1
    assert len(summary.error_summary) == 4


def test_validator_flags_zero_quantity_and_ambiguous_specs_as_warnings() -> None:
    mapping = {"part_number": "PN", "name": "Desc", "manufacturer": "Make", "quantity": "Qty", "unit_price": "Price"}
    row = normalize_import_row(
        {
            "PN": "PLT-100",
            "Desc": "Mounting Plate 100x50",
            "Make": "BOSCH",
            "Qty": "0",
            "Price": "250",
        },
        mapping,
        row_number=1,
    )
    summary = validate_normalized_rows([row])
    assert summary.outcomes[1].status == ImportRowValidationStatus.WARNING
    warn_codes = {w["code"] for w in summary.outcomes[1].warnings}
    assert {"ZERO_QUANTITY", "AMBIGUOUS_SPECIFICATIONS"}.issubset(warn_codes)
