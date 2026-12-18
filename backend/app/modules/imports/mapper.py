"""Supplier spreadsheet column detection, manual mapping, and Phase 4 normalization."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from fastapi import status

from app.core.exceptions import AppException
from app.db.enums import PartCondition
from app.modules.normalization.attributes import extract_technical_attributes
from app.modules.normalization.rules import (
    normalize_manufacturer,
    normalize_part_number,
    normalize_search_query,
)

CANONICAL_IMPORT_FIELDS: Tuple[str, ...] = (
    "part_number",
    "name",
    "description",
    "manufacturer",
    "category",
    "quantity",
    "unit",
    "unit_price",
    "currency",
    "condition",
    "warehouse_location",
)

REQUIRED_IMPORT_FIELDS: Tuple[str, ...] = ("part_number", "name", "quantity")

# Ordered exact synonyms (lowercased punctuation-stripped header strings)
_HEADER_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "part_number": (
        "part number",
        "part no",
        "part num",
        "part #",
        "part id",
        "pn",
        "p/n",
        "sku",
        "item code",
        "item no",
        "item number",
        "oem number",
        "oem no",
        "oem part number",
        "mfr part",
        "manufacturer part number",
        "catalog number",
        "catalogue no",
        "material code",
    ),
    "name": (
        "name",
        "part name",
        "item name",
        "product name",
        "component name",
        "title",
        "item description",
        "part description",
        "short description",
        "description",
    ),
    "description": (
        "detailed description",
        "long description",
        "specs",
        "specifications",
        "technical description",
        "notes",
        "remarks",
    ),
    "manufacturer": (
        "manufacturer",
        "brand",
        "make",
        "mfg",
        "mfr",
        "oem",
        "maker",
        "vendor brand",
    ),
    "category": (
        "category",
        "part category",
        "item category",
        "product category",
        "component type",
        "family",
        "group",
    ),
    "quantity": (
        "quantity",
        "qty",
        "available quantity",
        "available qty",
        "qty available",
        "stock",
        "stock qty",
        "stock quantity",
        "on hand",
        "qty on hand",
        "in stock",
        "count",
    ),
    "unit": (
        "unit",
        "uom",
        "unit of measure",
        "qty unit",
        "quantity unit",
    ),
    "unit_price": (
        "unit price",
        "price",
        "rate",
        "unit rate",
        "cost",
        "unit cost",
        "selling price",
        "mrp",
    ),
    "currency": (
        "currency",
        "curr",
        "price currency",
    ),
    "condition": (
        "condition",
        "item condition",
        "part condition",
        "grade",
        "stock condition",
    ),
    "warehouse_location": (
        "warehouse location",
        "location",
        "bin",
        "bin location",
        "rack",
        "aisle",
        "shelf",
        "warehouse",
        "storage location",
    ),
}

_DISCRETE_COUNT_UNITS: Dict[str, Tuple[str, int]] = {
    "pc": ("PCS", 1),
    "pcs": ("PCS", 1),
    "piece": ("PCS", 1),
    "pieces": ("PCS", 1),
    "no": ("PCS", 1),
    "nos": ("PCS", 1),
    "number": ("PCS", 1),
    "unit": ("PCS", 1),
    "units": ("PCS", 1),
    "ea": ("PCS", 1),
    "each": ("PCS", 1),
    "set": ("SET", 1),
    "sets": ("SET", 1),
    "pair": ("PAIR", 1),
    "pairs": ("PAIR", 1),
    "kit": ("KIT", 1),
    "kits": ("KIT", 1),
    "dozen": ("PCS", 12),
    "doz": ("PCS", 12),
}

_CONDITION_ALIASES: Dict[str, PartCondition] = {
    "new": PartCondition.NEW,
    "brand new": PartCondition.NEW,
    "unused new": PartCondition.NEW,
    "fresh": PartCondition.NEW,
    "refurbished": PartCondition.REFURBISHED,
    "refurb": PartCondition.REFURBISHED,
    "reconditioned": PartCondition.REFURBISHED,
    "rebuilt": PartCondition.REFURBISHED,
    "surplus": PartCondition.SURPLUS_UNUSED,
    "surplus unused": PartCondition.SURPLUS_UNUSED,
    "new surplus": PartCondition.SURPLUS_UNUSED,
    "old stock": PartCondition.SURPLUS_UNUSED,
    "nos": PartCondition.SURPLUS_UNUSED,
    "used": PartCondition.USED_TESTED,
    "used tested": PartCondition.USED_TESTED,
    "tested": PartCondition.USED_TESTED,
    "pulled": PartCondition.USED_TESTED,
    "recovered": PartCondition.USED_TESTED,
}

_CURRENCY_SYMBOLS: Dict[str, str] = {
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "inr": "INR",
    "$": "USD",
    "usd": "USD",
    "€": "EUR",
    "eur": "EUR",
    "£": "GBP",
    "gbp": "GBP",
}


@dataclass(frozen=True)
class ColumnMappingDetection:
    """Result of auto-detecting supplier column headers to canonical import fields."""

    mapping: Dict[str, str]  # canonical_field -> source_header
    confidence: Dict[str, float]  # canonical_field -> 0.0..1.0
    uncertain_fields: List[str]
    unmapped_headers: List[str]
    missing_required_fields: List[str]


@dataclass
class NormalizedImportRowData:
    """Normalized representation of a single spreadsheet row, keeping raw values intact."""

    row_number: int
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
    raw_price: Optional[str] = None
    currency: str = "INR"
    raw_currency: Optional[str] = None
    condition: Optional[PartCondition] = None
    raw_condition: Optional[str] = None
    warehouse_location: Optional[str] = None
    extracted_specs: Dict[str, Any] = field(default_factory=dict)
    provenance: Dict[str, Any] = field(default_factory=dict)
    parse_issues: List[Dict[str, str]] = field(default_factory=list)


def _clean_header_token(header: str) -> str:
    cleaned = re.sub(r"[_\-\s]+", " ", header).strip().lower()
    return cleaned


def detect_column_mapping(headers: List[str]) -> ColumnMappingDetection:
    """Auto-detect mappings from supplier spreadsheet headers to canonical fields."""
    candidates: List[Tuple[float, str, str]] = []  # (score, canonical_field, header)

    for header in headers:
        cleaned = _clean_header_token(header)
        alpha_only = re.sub(r"[^a-z0-9#/\s]", " ", cleaned).strip()
        alpha_only = re.sub(r"\s+", " ", alpha_only)

        for field_name, synonyms in _HEADER_SYNONYMS.items():
            best_score = 0.0
            for syn in synonyms:
                if alpha_only == syn or cleaned == syn:
                    best_score = max(best_score, 1.0)
                    break
                if len(syn) >= 4 and (f" {syn} " in f" {alpha_only} " or alpha_only.startswith(syn)):
                    best_score = max(best_score, 0.72)
            if best_score > 0.0:
                candidates.append((best_score, field_name, header))

    # Special nuance: if both "Item Name" and "Description" exist, ensure Name gets "Item Name"
    # and Description gets "Description" instead of Name stealing "Description".
    has_explicit_name = any(
        _clean_header_token(h) in {"name", "part name", "item name", "product name", "component name", "title"}
        for h in headers
    )
    if has_explicit_name:
        refined: List[Tuple[float, str, str]] = []
        for score, field_name, hdr in candidates:
            if field_name == "name" and _clean_header_token(hdr) in {"description", "item description", "part description"}:
                refined.append((0.65, "description", hdr))
            else:
                refined.append((score, field_name, hdr))
        candidates = refined

    # Greedy assignment highest score first, 1-to-1 between field and source header
    candidates.sort(key=lambda item: (-item[0], CANONICAL_IMPORT_FIELDS.index(item[1]), headers.index(item[2])))
    mapping: Dict[str, str] = {}
    confidence: Dict[str, float] = {}
    used_headers: set[str] = set()

    for score, field_name, header in candidates:
        if field_name in mapping or header in used_headers:
            continue
        mapping[field_name] = header
        confidence[field_name] = score
        used_headers.add(header)

    uncertain = [f for f, sc in confidence.items() if sc < 0.9]
    unmapped = [h for h in headers if h not in used_headers]
    missing_req = [f for f in REQUIRED_IMPORT_FIELDS if f not in mapping]

    return ColumnMappingDetection(
        mapping=mapping,
        confidence=confidence,
        uncertain_fields=uncertain,
        unmapped_headers=unmapped,
        missing_required_fields=missing_req,
    )


def validate_manual_column_mapping(
    headers: List[str],
    mapping: Dict[str, str],
) -> Dict[str, str]:
    """Validate and clean user-supplied canonical_field -> source_header mapping."""
    valid_headers = set(headers)
    valid_fields = set(CANONICAL_IMPORT_FIELDS)
    cleaned: Dict[str, str] = {}
    used_headers: Dict[str, str] = {}

    for field_name, source_header in mapping.items():
        if field_name not in valid_fields:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_COLUMN_MAPPING",
                f"Unknown target field '{field_name}'.",
            )
        if not isinstance(source_header, str) or not source_header.strip():
            continue
        if source_header not in valid_headers:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_COLUMN_MAPPING",
                f"Mapped column '{source_header}' does not exist in uploaded headers.",
            )
        if source_header in used_headers:
            raise AppException(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_COLUMN_MAPPING",
                f"Source column '{source_header}' is mapped to multiple fields ('{used_headers[source_header]}' and '{field_name}').",
            )
        cleaned[field_name] = source_header
        used_headers[source_header] = field_name

    return cleaned


def _parse_quantity_and_unit(
    raw_qty: Optional[str],
    raw_unit_col: Optional[str],
) -> Tuple[Optional[int], Optional[str], Optional[str], Optional[Dict[str, str]]]:
    """Parse quantity & discrete count unit safely without truncating decimals or guessing weights."""
    if raw_qty is None or not raw_qty.strip():
        return None, None, None, {"code": "MISSING_QUANTITY", "field": "quantity", "message": "Quantity is missing."}

    qty_text = raw_qty.strip()
    inline_unit: Optional[str] = None
    match = re.match(r"^(-?\d[\d,]*(?:\.\d+)?)\s*([A-Za-z]+)?$", qty_text)
    if not match:
        return None, raw_unit_col, None, {
            "code": "INVALID_QUANTITY",
            "field": "quantity",
            "message": f"Unrecognized quantity format '{qty_text}'.",
        }

    num_str = match.group(1).replace(",", "")
    if match.group(2):
        inline_unit = match.group(2).strip()

    try:
        dec = Decimal(num_str)
    except InvalidOperation:
        return None, inline_unit or raw_unit_col, None, {
            "code": "INVALID_QUANTITY",
            "field": "quantity",
            "message": f"Invalid numeric quantity '{qty_text}'.",
        }

    if dec < 0:
        return None, inline_unit or raw_unit_col, None, {
            "code": "NEGATIVE_QUANTITY",
            "field": "quantity",
            "message": f"Quantity cannot be negative ('{qty_text}').",
        }

    if dec != dec.to_integral_value():
        return None, inline_unit or raw_unit_col, None, {
            "code": "NON_INTEGER_QUANTITY",
            "field": "quantity",
            "message": f"Quantity '{qty_text}' must be a whole integer count.",
        }

    base_qty = int(dec)

    # Reconcile explicit unit column vs inline unit
    effective_raw_unit = raw_unit_col.strip() if raw_unit_col and raw_unit_col.strip() else inline_unit
    if raw_unit_col and raw_unit_col.strip() and inline_unit and raw_unit_col.strip().lower() != inline_unit.lower():
        return None, effective_raw_unit, None, {
            "code": "CONFLICTING_UNIT",
            "field": "unit",
            "message": f"Conflicting units in quantity ('{inline_unit}') and unit column ('{raw_unit_col}').",
        }

    if not effective_raw_unit:
        return base_qty, None, "PCS", None

    unit_conv = _DISCRETE_COUNT_UNITS.get(effective_raw_unit.lower())
    if unit_conv is None:
        return None, effective_raw_unit, None, {
            "code": "UNSUPPORTED_UNIT",
            "field": "unit",
            "message": f"Unit '{effective_raw_unit}' is not a supported discrete stock count unit (e.g., pcs, units, set, pair, dozen).",
        }

    norm_unit, multiplier = unit_conv
    return base_qty * multiplier, effective_raw_unit, norm_unit, None


def _parse_price_and_currency(
    raw_price: Optional[str],
    raw_currency: Optional[str],
) -> Tuple[Optional[Decimal], str, Optional[Dict[str, str]]]:
    detected_curr = "INR"
    if raw_currency and raw_currency.strip():
        curr_clean = raw_currency.strip()
        mapped_curr = _CURRENCY_SYMBOLS.get(curr_clean.lower())
        if mapped_curr:
            detected_curr = mapped_curr
        elif re.fullmatch(r"[A-Za-z]{3}", curr_clean):
            detected_curr = curr_clean.upper()
        else:
            return None, "INR", {
                "code": "INVALID_CURRENCY",
                "field": "currency",
                "message": f"Unsupported currency code '{curr_clean}'. Expected 3-letter ISO code such as INR or USD.",
            }

    if raw_price is None or not raw_price.strip():
        return None, detected_curr, None

    price_text = raw_price.strip()
    inferred_curr: Optional[str] = None
    for sym, code in (("₹", "INR"), ("$", "USD"), ("€", "EUR"), ("£", "GBP")):
        if sym in price_text:
            inferred_curr = code
            price_text = price_text.replace(sym, "").strip()
    prefix_match = re.match(r"^(INR|USD|EUR|GBP|Rs\.?)\s+(.+)$", price_text, re.IGNORECASE)
    if prefix_match:
        inferred_curr = _CURRENCY_SYMBOLS.get(prefix_match.group(1).lower(), prefix_match.group(1).upper())
        price_text = prefix_match.group(2).strip()

    if inferred_curr and (not raw_currency or not raw_currency.strip()):
        detected_curr = inferred_curr

    cleaned_num = price_text.replace(",", "")
    try:
        dec_price = Decimal(cleaned_num)
    except InvalidOperation:
        return None, detected_curr, {
            "code": "INVALID_PRICE",
            "field": "unit_price",
            "message": f"Invalid unit price '{raw_price}'.",
        }

    if dec_price < 0:
        return None, detected_curr, {
            "code": "NEGATIVE_PRICE",
            "field": "unit_price",
            "message": f"Unit price cannot be negative ('{raw_price}').",
        }

    return dec_price.quantize(Decimal("0.01")), detected_curr, None


def _parse_condition(raw_cond: Optional[str]) -> Tuple[Optional[PartCondition], Optional[Dict[str, str]]]:
    if raw_cond is None or not raw_cond.strip():
        return PartCondition.NEW, None
    key = re.sub(r"[_\-\s]+", " ", raw_cond).strip().lower()
    mapped = _CONDITION_ALIASES.get(key)
    if mapped is None:
        return None, {
            "code": "INVALID_CONDITION",
            "field": "condition",
            "message": f"Unrecognized part condition '{raw_cond}'.",
        }
    return mapped, None


def normalize_import_row(
    raw_data: Dict[str, Any],
    column_mapping: Dict[str, str],
    *,
    row_number: int,
) -> NormalizedImportRowData:
    """Apply Phase 4 deterministic normalization to a single raw spreadsheet row."""

    def _get(field_key: str) -> Optional[str]:
        col = column_mapping.get(field_key)
        if not col:
            return None
        val = raw_data.get(col)
        if val is None:
            return None
        s = str(val).strip()
        return s if s else None

    raw_pn = _get("part_number")
    norm_pn = normalize_part_number(raw_pn)

    name_col = _get("name")
    desc_col = _get("description")
    raw_name_combined = (
        f"{name_col} — {desc_col}"
        if name_col and desc_col and desc_col.lower() not in name_col.lower()
        else (name_col or desc_col)
    )
    norm_name = normalize_search_query(raw_name_combined)

    raw_mfg = _get("manufacturer")
    norm_mfg = normalize_manufacturer(raw_mfg)
    raw_cat = _get("category")
    norm_cat = raw_cat.strip()[:100] if raw_cat else None

    raw_qty = _get("quantity")
    raw_unit_col = _get("unit")
    norm_qty, effective_raw_unit, norm_unit, qty_issue = _parse_quantity_and_unit(raw_qty, raw_unit_col)

    raw_price = _get("unit_price")
    raw_curr = _get("currency")
    dec_price, norm_curr, price_issue = _parse_price_and_currency(raw_price, raw_curr)

    raw_cond = _get("condition")
    norm_cond, cond_issue = _parse_condition(raw_cond)

    raw_loc = _get("warehouse_location")
    norm_loc = raw_loc[:120] if raw_loc else None

    issues: List[Dict[str, str]] = []
    for issue in (qty_issue, price_issue, cond_issue):
        if issue is not None:
            issues.append(issue)

    specs_obj = extract_technical_attributes(
        name=name_col,
        description=desc_col,
        canonical_part_number=raw_pn,
        manufacturer=raw_mfg,
        category=norm_cat,
    )
    extracted_specs_dict = specs_obj.model_dump(
        include={
            "bore_mm",
            "od_mm",
            "length_mm",
            "width_mm",
            "height_mm",
            "thickness_mm",
            "voltage_v",
            "power_w",
            "current_a",
            "frequency_hz",
            "material",
            "thread_size",
            "thread_pitch_mm",
            "thread_spec",
            "bearing_type",
            "seal_type",
            "additional_specs",
            "ambiguous_values",
        }
    )

    provenance: Dict[str, Any] = {
        "column_mapping_used": dict(column_mapping),
        "part_number": {
            "raw": raw_pn,
            "normalized": norm_pn,
            "source_column": column_mapping.get("part_number"),
        },
        "manufacturer": {
            "raw": raw_mfg,
            "normalized": norm_mfg,
            "source_column": column_mapping.get("manufacturer"),
        },
        "quantity": {
            "raw": raw_qty,
            "raw_unit": effective_raw_unit,
            "normalized": norm_qty,
            "normalized_unit": norm_unit,
            "source_column": column_mapping.get("quantity"),
        },
    }

    return NormalizedImportRowData(
        row_number=row_number,
        raw_part_number=raw_pn,
        normalized_part_number=norm_pn,
        raw_name=raw_name_combined,
        normalized_name=norm_name,
        raw_manufacturer=raw_mfg,
        normalized_manufacturer=norm_mfg,
        category=norm_cat,
        raw_quantity=raw_qty,
        normalized_quantity=norm_qty,
        raw_unit=effective_raw_unit,
        normalized_unit=norm_unit,
        unit_price=dec_price,
        raw_price=raw_price,
        currency=norm_curr,
        raw_currency=raw_curr,
        condition=norm_cond,
        raw_condition=raw_cond,
        warehouse_location=norm_loc,
        extracted_specs=extracted_specs_dict,
        provenance=provenance,
        parse_issues=issues,
    )
