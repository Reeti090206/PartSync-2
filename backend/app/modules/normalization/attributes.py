"""Deterministic technical attribute extraction and unit normalization.

Extracts engineering specifications from structured ``Part.specs`` JSONB and unstructured
text (part name, description, canonical part number, manufacturer) without inventing missing
values, overwriting verified structured specs, or guessing ambiguous measurements.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.modules.normalization.rules import normalize_manufacturer, normalize_part_number

# ---------------------------------------------------------------------------
# Enums & Output Schemas
# ---------------------------------------------------------------------------


class AttributeSource(str, Enum):
    STRUCTURED_SPECS = "STRUCTURED_SPECS"
    MODEL_FIELD = "MODEL_FIELD"
    TEXT_EXTRACTED = "TEXT_EXTRACTED"


class AttributeConfidence(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    AMBIGUOUS = "AMBIGUOUS"


class NormalizedAttribute(BaseModel):
    """Single normalized engineering attribute with original-value provenance."""

    name: str
    value: Any
    unit: Optional[str] = None
    original_value: Any = None
    original_unit: Optional[str] = None
    source: AttributeSource
    confidence: AttributeConfidence = AttributeConfidence.HIGH
    source_text: Optional[str] = None


class AmbiguousAttribute(BaseModel):
    """Records uncertain, conflicting, or unitless values without guessing."""

    raw_text: str
    candidate_attributes: List[str] = Field(default_factory=list)
    reason: str


class ExtractedTechnicalSpecs(BaseModel):
    """Canonical technical specification snapshot for a spare part."""

    bore_mm: Optional[float] = None
    od_mm: Optional[float] = None
    length_mm: Optional[float] = None
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    thickness_mm: Optional[float] = None
    voltage_v: Optional[float] = None
    power_w: Optional[float] = None
    current_a: Optional[float] = None
    frequency_hz: Optional[float] = None
    material: Optional[str] = None
    thread_size: Optional[str] = None
    thread_pitch_mm: Optional[float] = None
    thread_spec: Optional[str] = None
    bearing_type: Optional[str] = None
    seal_type: Optional[str] = None
    manufacturer: Optional[str] = None
    model_number: Optional[str] = None
    additional_specs: Dict[str, Any] = Field(default_factory=dict)
    attributes: Dict[str, NormalizedAttribute] = Field(default_factory=dict)
    ambiguous_values: List[AmbiguousAttribute] = Field(default_factory=list)
    source_texts: Dict[str, Optional[str]] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Unit Conversion Tables & Helpers
# ---------------------------------------------------------------------------

# Maps lowercased unit token -> (canonical_base_unit, multiplier)
_LENGTH_UNITS: Dict[str, Tuple[str, float]] = {
    "mm": ("mm", 1.0),
    "millimeter": ("mm", 1.0),
    "millimeters": ("mm", 1.0),
    "millimetre": ("mm", 1.0),
    "millimetres": ("mm", 1.0),
    "cm": ("mm", 10.0),
    "centimeter": ("mm", 10.0),
    "centimeters": ("mm", 10.0),
    "centimetre": ("mm", 10.0),
    "centimetres": ("mm", 10.0),
    "m": ("mm", 1000.0),
    "meter": ("mm", 1000.0),
    "meters": ("mm", 1000.0),
    "metre": ("mm", 1000.0),
    "metres": ("mm", 1000.0),
    "in": ("mm", 25.4),
    "inch": ("mm", 25.4),
    "inches": ("mm", 25.4),
    '"': ("mm", 25.4),
}

_VOLTAGE_UNITS: Dict[str, Tuple[str, float]] = {
    "v": ("V", 1.0),
    "volt": ("V", 1.0),
    "volts": ("V", 1.0),
    "vac": ("V", 1.0),
    "vdc": ("V", 1.0),
    "kv": ("V", 1000.0),
    "kilovolt": ("V", 1000.0),
    "kilovolts": ("V", 1000.0),
    "mv": ("V", 0.001),
    "millivolt": ("V", 0.001),
    "millivolts": ("V", 0.001),
}

_CURRENT_UNITS: Dict[str, Tuple[str, float]] = {
    "a": ("A", 1.0),
    "amp": ("A", 1.0),
    "amps": ("A", 1.0),
    "ampere": ("A", 1.0),
    "amperes": ("A", 1.0),
    "ma": ("A", 0.001),
    "milliamp": ("A", 0.001),
    "milliamps": ("A", 0.001),
    "milliampere": ("A", 0.001),
    "milliamperes": ("A", 0.001),
    "ka": ("A", 1000.0),
    "kiloamp": ("A", 1000.0),
    "kiloamps": ("A", 1000.0),
}

_FREQUENCY_UNITS: Dict[str, Tuple[str, float]] = {
    "hz": ("Hz", 1.0),
    "hertz": ("Hz", 1.0),
    "khz": ("Hz", 1000.0),
    "kilohertz": ("Hz", 1000.0),
    "mhz": ("Hz", 1_000_000.0),
    "megahertz": ("Hz", 1_000_000.0),
}

# Power requires case sensitivity for mW (milliwatt) vs MW (megawatt).
_POWER_UNITS_CASE_SENSITIVE: Dict[str, Tuple[str, float]] = {
    "mW": ("W", 0.001),
    "MW": ("W", 1_000_000.0),
}

_POWER_UNITS_LOWER: Dict[str, Tuple[str, float]] = {
    "w": ("W", 1.0),
    "watt": ("W", 1.0),
    "watts": ("W", 1.0),
    "kw": ("W", 1000.0),
    "kilowatt": ("W", 1000.0),
    "kilowatts": ("W", 1000.0),
    "milliwatt": ("W", 0.001),
    "milliwatts": ("W", 0.001),
    "megawatt": ("W", 1_000_000.0),
    "megawatts": ("W", 1_000_000.0),
    "hp": ("W", 745.7),
    "horsepower": ("W", 745.7),
}

_CANONICAL_UNIT_LABELS: Dict[str, str] = {
    "mm": "mm",
    "cm": "cm",
    "m": "m",
    "in": "in",
    "inch": "inch",
    "inches": "inches",
    '"': "inch",
    "v": "V",
    "vac": "VAC",
    "vdc": "VDC",
    "kv": "kV",
    "mv": "mV",
    "w": "W",
    "kw": "kW",
    "mw": "mW",
    "MW": "MW",
    "mW": "mW",
    "hp": "HP",
    "a": "A",
    "ma": "mA",
    "ka": "kA",
    "hz": "Hz",
    "khz": "kHz",
    "mhz": "MHz",
}


def _round_clean(value: float) -> float:
    return round(value, 6)


def _parse_numeric_or_fraction(raw: str) -> Optional[float]:
    text = raw.strip()
    if "/" in text:
        parts = text.split("/", 1)
        try:
            num = float(parts[0].strip())
            den = float(parts[1].strip())
            if den == 0:
                return None
            return num / den
        except ValueError:
            return None
    try:
        return float(text)
    except ValueError:
        return None


def normalize_unit_value(
    value: Any,
    unit: Optional[str],
    domain: str,
) -> Optional[Tuple[float, str, Any, Optional[str]]]:
    """Convert a scalar or ``'<number> <unit>'`` value into its canonical engineering base unit.

    Returns ``(normalized_float, base_unit, original_value, original_unit)`` or ``None`` if
    invalid/ambiguous.
    """
    if isinstance(value, bool) or value is None:
        return None

    original_value = value
    raw_unit = unit.strip() if isinstance(unit, str) and unit.strip() else None
    numeric_val: Optional[float] = None

    if isinstance(value, (int, float)):
        numeric_val = float(value)
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        match = re.match(
            r"^(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*([A-Za-z\"]+)?$",
            stripped,
        )
        if not match:
            return None
        numeric_val = _parse_numeric_or_fraction(match.group(1))
        if match.group(2):
            raw_unit = match.group(2).strip()
    else:
        return None

    if numeric_val is None or numeric_val < 0:
        return None

    if domain == "length":
        resolved_unit = (raw_unit or "mm").lower()
        conv = _LENGTH_UNITS.get(resolved_unit)
    elif domain == "voltage":
        resolved_unit = (raw_unit or "v").lower()
        conv = _VOLTAGE_UNITS.get(resolved_unit)
    elif domain == "power":
        if raw_unit in _POWER_UNITS_CASE_SENSITIVE:
            conv = _POWER_UNITS_CASE_SENSITIVE[raw_unit]
            resolved_unit = raw_unit
        else:
            resolved_unit = (raw_unit or "w").lower()
            conv = _POWER_UNITS_LOWER.get(resolved_unit)
    elif domain == "current":
        resolved_unit = (raw_unit or "a").lower()
        conv = _CURRENT_UNITS.get(resolved_unit)
    elif domain == "frequency":
        resolved_unit = (raw_unit or "hz").lower()
        conv = _FREQUENCY_UNITS.get(resolved_unit)
    else:
        return None

    if conv is None:
        return None

    base_unit, factor = conv
    orig_unit_label = _CANONICAL_UNIT_LABELS.get(resolved_unit, raw_unit or base_unit)
    return (_round_clean(numeric_val * factor), base_unit, original_value, orig_unit_label)


# ---------------------------------------------------------------------------
# Controlled Vocabularies (Materials, Bearing Types, Seal Types, OEMs)
# ---------------------------------------------------------------------------

_MATERIAL_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:ss\s*316l?|aisi\s*316l?|316l?)\b", re.IGNORECASE), "STAINLESS_STEEL_316"),
    (re.compile(r"\b(?:ss\s*304l?|aisi\s*304l?|304l?)\b", re.IGNORECASE), "STAINLESS_STEEL_304"),
    (re.compile(r"\bstainless\s+steel\b|\bss\b", re.IGNORECASE), "STAINLESS_STEEL"),
    (re.compile(r"\bchrome\s+steel\b|\b52100\b|\bgcr15\b", re.IGNORECASE), "CHROME_STEEL"),
    (re.compile(r"\bcarbon\s+steel\b|\bmild\s+steel\b", re.IGNORECASE), "CARBON_STEEL"),
    (re.compile(r"\bcast\s+iron\b|\bductile\s+iron\b", re.IGNORECASE), "CAST_IRON"),
    (re.compile(r"\bbrass\b", re.IGNORECASE), "BRASS"),
    (re.compile(r"\bbronze\b", re.IGNORECASE), "BRONZE"),
    (re.compile(r"\balumin(?:um|ium)\b", re.IGNORECASE), "ALUMINUM"),
    (re.compile(r"\bcopper\b", re.IGNORECASE), "COPPER"),
    (re.compile(r"\b(?:viton|fkm)\b", re.IGNORECASE), "VITON_FKM"),
    (re.compile(r"\b(?:nbr|nitrile(?:\s+rubber)?|buna-?n)\b", re.IGNORECASE), "NBR_NITRILE"),
    (re.compile(r"\b(?:ptfe|teflon)\b", re.IGNORECASE), "PTFE"),
    (re.compile(r"\bepdm\b", re.IGNORECASE), "EPDM"),
    (re.compile(r"\bnylon\b|\bpolyamide\b", re.IGNORECASE), "NYLON"),
    (re.compile(r"\bpolyurethane\b|\bpu\b", re.IGNORECASE), "POLYURETHANE"),
    (re.compile(r"\bceramic\b|\bsi3n4\b", re.IGNORECASE), "CERAMIC"),
    (re.compile(r"\bsteel\b", re.IGNORECASE), "STEEL"),
)

_BEARING_TYPE_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bdeep\s+groove\s+ball(?:\s+bearing)?\b", re.IGNORECASE), "DEEP_GROOVE_BALL"),
    (re.compile(r"\bangular\s+contact\s+ball(?:\s+bearing)?\b", re.IGNORECASE), "ANGULAR_CONTACT_BALL"),
    (re.compile(r"\bself[- ]aligning\s+ball(?:\s+bearing)?\b", re.IGNORECASE), "SELF_ALIGNING_BALL"),
    (re.compile(r"\bthrust\s+ball(?:\s+bearing)?\b", re.IGNORECASE), "THRUST_BALL"),
    (re.compile(r"\btaper(?:ed)?\s+roller(?:\s+bearing)?\b", re.IGNORECASE), "TAPERED_ROLLER"),
    (re.compile(r"\bcylindrical\s+roller(?:\s+bearing)?\b", re.IGNORECASE), "CYLINDRICAL_ROLLER"),
    (re.compile(r"\bspherical\s+roller(?:\s+bearing)?\b", re.IGNORECASE), "SPHERICAL_ROLLER"),
    (re.compile(r"\bneedle\s+roller(?:\s+bearing)?\b", re.IGNORECASE), "NEEDLE_ROLLER"),
    (re.compile(r"\bpillow\s+block(?:\s+bearing)?\b", re.IGNORECASE), "PILLOW_BLOCK"),
)

_KNOWN_OEMS: Tuple[str, ...] = (
    "SCHNEIDER ELECTRIC",
    "ALLEN-BRADLEY",
    "BOSCH REXROTH",
    "SEW-EURODRIVE",
    "MITSUBISHI",
    "BONFIGLIOLI",
    "ROCKWELL",
    "DANFOSS",
    "SIEMENS",
    "TIMKEN",
    "PARKER",
    "REXROTH",
    "OMRON",
    "EATON",
    "FESTO",
    "NACHI",
    "KOYO",
    "SKF",
    "FAG",
    "INA",
    "NSK",
    "NTN",
    "ABB",
    "SMC",
    "WEG",
)

# ---------------------------------------------------------------------------
# Regex Extractors
# ---------------------------------------------------------------------------

_LABELED_LENGTH_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "bore_mm",
        re.compile(
            r"\b(?:bore|inner\s+diameter|i\.?d\.?)\s*(?:[:=]|\bis\b)?\s*"
            r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")",
            re.IGNORECASE,
        ),
    ),
    (
        "od_mm",
        re.compile(
            r"\b(?:outer\s+diameter|outside\s+diameter|o\.?d\.?)\s*(?:[:=]|\bis\b)?\s*"
            r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")",
            re.IGNORECASE,
        ),
    ),
    (
        "length_mm",
        re.compile(
            r"\b(?:length|len)\s*(?:[:=]|\bis\b)?\s*"
            r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")",
            re.IGNORECASE,
        ),
    ),
    (
        "width_mm",
        re.compile(
            r"\b(?:width|wid)\s*(?:[:=]|\bis\b)?\s*"
            r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")",
            re.IGNORECASE,
        ),
    ),
    (
        "height_mm",
        re.compile(
            r"\b(?:height|ht)\s*(?:[:=]|\bis\b)?\s*"
            r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")",
            re.IGNORECASE,
        ),
    ),
    (
        "thickness_mm",
        re.compile(
            r"\b(?:thickness|thick|thk)\s*(?:[:=]|\bis\b)?\s*"
            r"(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")",
            re.IGNORECASE,
        ),
    ),
)

_REVERSE_LABELED_LENGTH_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "bore_mm",
        re.compile(
            r"\b(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")\s+"
            r"(?:bore|inner\s+diameter|i\.?d\.?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "od_mm",
        re.compile(
            r"\b(\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")\s+"
            r"(?:outer\s+diameter|outside\s+diameter|o\.?d\.?)\b",
            re.IGNORECASE,
        ),
    ),
)

_BEARING_TRIPLET_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)"
    r"(?:\s*(mm|cm|m|in(?:ch(?:es)?)?|\"))?\b",
    re.IGNORECASE,
)
_GENERIC_PAIR_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|in(?:ch(?:es)?)?|\")?\b",
    re.IGNORECASE,
)

_VOLTAGE_RANGE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*[-–/]\s*(\d+(?:\.\d+)?)\s*(k?v(?:ac|dc)?|mv|volts?)\b",
    re.IGNORECASE,
)
_VOLTAGE_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(k?v(?:ac|dc)?|mv|volts?)\b",
    re.IGNORECASE,
)
_POWER_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(mW|MW|kW|kw|w|watts?|kilowatts?|milliwatts?|megawatts?|hp|horsepower)\b"
)
_CURRENT_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(ma|ka|amps?|amperes?|a)\b",
    re.IGNORECASE,
)
_FREQ_DUAL_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*(khz|mhz|hz|hertz)\b",
    re.IGNORECASE,
)
_FREQ_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(khz|mhz|hz|hertz|kilohertz|megahertz)\b",
    re.IGNORECASE,
)

_METRIC_THREAD_RE = re.compile(
    r"(?<![A-Za-z0-9])(M[1-9]\d*(?:\.\d+)?)\s*[x\u00d7]\s*(\d+(?:\.\d+)?)\b"
    r"|(?<![A-Za-z0-9])(M[1-9]\d*)(?=\s+(?:thread|bolt|screw|nut|stud|plug|tap)\b)",
    re.IGNORECASE,
)
_IMPERIAL_THREAD_RE = re.compile(
    r"\b(\d+/\d+(?:-\d+)?|\d+(?:\.\d+)?-\d+)\s*(?:(?:in(?:ch)?|\")\s*)?(UNC|UNF|UNEF|BSP|BSPT|NPT|NPTF)\b"
    r"|\b(G)\s*(\d+/\d+)\b",
    re.IGNORECASE,
)
_SEAL_CODE_RE = re.compile(
    r"(?:^|[\s\-_/])(2RS1|2RSR|2RS|RS|ZZ|2Z|DDU|LLU|VV|OPEN)\b",
    re.IGNORECASE,
)
_SEAL_PHRASE_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:double\s+)?rubber\s+seal(?:ed)?\b", re.IGNORECASE), "2RS"),
    (re.compile(r"\b(?:double\s+)?metal\s+shield(?:ed)?\b", re.IGNORECASE), "ZZ"),
    (re.compile(r"\bopen\s+(?:type|bearing)\b", re.IGNORECASE), "OPEN"),
)
_MODEL_LABELED_RE = re.compile(
    r"\b(?:model(?:\s+no\.?|\s+number)?|p/?n|part\s*(?:no\.?|number))\s*[:=#-]?\s*([A-Za-z0-9][A-Za-z0-9\-_/.]{1,40})",
    re.IGNORECASE,
)
_IP_RATING_RE = re.compile(r"\b(IP\d{2})\b", re.IGNORECASE)
_POLES_RE = re.compile(r"\b(\d+)\s*-?\s*poles?\b", re.IGNORECASE)
_RPM_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*rpm\b", re.IGNORECASE)
_PRESSURE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(bar|psi|kpa|mpa)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Structured Specs Ingestion
# ---------------------------------------------------------------------------

_STRUCTURED_FIELD_MAP: Dict[str, Tuple[str, str, Optional[str]]] = {
    "bore_mm": ("bore_mm", "length", "mm"),
    "id_mm": ("bore_mm", "length", "mm"),
    "inner_diameter_mm": ("bore_mm", "length", "mm"),
    "bore": ("bore_mm", "length", None),
    "od_mm": ("od_mm", "length", "mm"),
    "outer_diameter_mm": ("od_mm", "length", "mm"),
    "od": ("od_mm", "length", None),
    "length_mm": ("length_mm", "length", "mm"),
    "length": ("length_mm", "length", None),
    "width_mm": ("width_mm", "length", "mm"),
    "width": ("width_mm", "length", None),
    "height_mm": ("height_mm", "length", "mm"),
    "height": ("height_mm", "length", None),
    "thickness_mm": ("thickness_mm", "length", "mm"),
    "thickness": ("thickness_mm", "length", None),
    "voltage_v": ("voltage_v", "voltage", "V"),
    "voltage_kv": ("voltage_v", "voltage", "kV"),
    "voltage": ("voltage_v", "voltage", None),
    "power_w": ("power_w", "power", "W"),
    "power_kw": ("power_w", "power", "kW"),
    "power_hp": ("power_w", "power", "HP"),
    "power": ("power_w", "power", None),
    "current_a": ("current_a", "current", "A"),
    "current_ma": ("current_a", "current", "mA"),
    "current": ("current_a", "current", None),
    "frequency_hz": ("frequency_hz", "frequency", "Hz"),
    "frequency_khz": ("frequency_hz", "frequency", "kHz"),
    "frequency": ("frequency_hz", "frequency", None),
}


def _set_attribute(
    result: ExtractedTechnicalSpecs,
    attr_name: str,
    value: Any,
    *,
    unit: Optional[str],
    original_value: Any,
    original_unit: Optional[str],
    source: AttributeSource,
    confidence: AttributeConfidence,
    source_text: Optional[str],
) -> None:
    if hasattr(result, attr_name):
        setattr(result, attr_name, value)
    else:
        result.additional_specs[attr_name] = value

    result.attributes[attr_name] = NormalizedAttribute(
        name=attr_name,
        value=value,
        unit=unit,
        original_value=original_value,
        original_unit=original_unit,
        source=source,
        confidence=confidence,
        source_text=source_text,
    )


def _ingest_structured_specs(result: ExtractedTechnicalSpecs, specs: Dict[str, Any]) -> None:
    for raw_key, raw_val in specs.items():
        if raw_val is None or raw_val == "":
            continue
        key = str(raw_key).strip().lower()

        if key in _STRUCTURED_FIELD_MAP:
            target_field, domain, default_unit = _STRUCTURED_FIELD_MAP[key]
            if target_field in result.attributes:
                continue
            converted = normalize_unit_value(raw_val, default_unit, domain)
            if converted is not None:
                norm_val, base_unit, orig_val, orig_unit = converted
                _set_attribute(
                    result,
                    target_field,
                    norm_val,
                    unit=base_unit,
                    original_value=orig_val,
                    original_unit=orig_unit,
                    source=AttributeSource.STRUCTURED_SPECS,
                    confidence=AttributeConfidence.HIGH,
                    source_text=f"specs.{raw_key}",
                )
            else:
                result.ambiguous_values.append(
                    AmbiguousAttribute(
                        raw_text=f"{raw_key}={raw_val}",
                        candidate_attributes=[target_field],
                        reason="Unparseable structured numeric/unit specification.",
                    )
                )
            continue

        if key == "material" and isinstance(raw_val, str):
            matched = _match_material(raw_val)
            norm_mat = matched[0] if matched else raw_val.strip().upper().replace(" ", "_")
            _set_attribute(
                result,
                "material",
                norm_mat,
                unit=None,
                original_value=raw_val,
                original_unit=None,
                source=AttributeSource.STRUCTURED_SPECS,
                confidence=AttributeConfidence.HIGH,
                source_text=f"specs.{raw_key}",
            )
        elif key == "bearing_type" and isinstance(raw_val, str):
            matched_bt = _match_bearing_type(raw_val)
            norm_bt = matched_bt[0] if matched_bt else raw_val.strip().upper().replace(" ", "_")
            _set_attribute(
                result,
                "bearing_type",
                norm_bt,
                unit=None,
                original_value=raw_val,
                original_unit=None,
                source=AttributeSource.STRUCTURED_SPECS,
                confidence=AttributeConfidence.HIGH,
                source_text=f"specs.{raw_key}",
            )
        elif key == "seal_type" and isinstance(raw_val, str):
            _set_attribute(
                result,
                "seal_type",
                raw_val.strip().upper(),
                unit=None,
                original_value=raw_val,
                original_unit=None,
                source=AttributeSource.STRUCTURED_SPECS,
                confidence=AttributeConfidence.HIGH,
                source_text=f"specs.{raw_key}",
            )
        elif key in {"thread_spec", "thread", "thread_size"} and isinstance(raw_val, str):
            _apply_thread_from_text(result, raw_val, source=AttributeSource.STRUCTURED_SPECS)
        elif key == "thread_pitch_mm":
            converted = normalize_unit_value(raw_val, "mm", "length")
            if converted is not None:
                _set_attribute(
                    result,
                    "thread_pitch_mm",
                    converted[0],
                    unit="mm",
                    original_value=raw_val,
                    original_unit=converted[3],
                    source=AttributeSource.STRUCTURED_SPECS,
                    confidence=AttributeConfidence.HIGH,
                    source_text=f"specs.{raw_key}",
                )
        elif key == "manufacturer" and isinstance(raw_val, str):
            norm_mfg = normalize_manufacturer(raw_val)
            if norm_mfg:
                _set_attribute(
                    result,
                    "manufacturer",
                    norm_mfg,
                    unit=None,
                    original_value=raw_val,
                    original_unit=None,
                    source=AttributeSource.STRUCTURED_SPECS,
                    confidence=AttributeConfidence.HIGH,
                    source_text=f"specs.{raw_key}",
                )
        elif key in {"model_number", "model"} and isinstance(raw_val, str):
            norm_model = normalize_part_number(raw_val)
            if norm_model:
                _set_attribute(
                    result,
                    "model_number",
                    norm_model,
                    unit=None,
                    original_value=raw_val,
                    original_unit=None,
                    source=AttributeSource.STRUCTURED_SPECS,
                    confidence=AttributeConfidence.HIGH,
                    source_text=f"specs.{raw_key}",
                )
        else:
            result.additional_specs[key] = raw_val


# ---------------------------------------------------------------------------
# Text Extraction Helpers
# ---------------------------------------------------------------------------


def _match_material(text: str) -> Optional[Tuple[str, str]]:
    for pattern, canonical in _MATERIAL_PATTERNS:
        if m := pattern.search(text):
            return canonical, m.group(0)
    return None


def _match_bearing_type(text: str) -> Optional[Tuple[str, str]]:
    for pattern, canonical in _BEARING_TYPE_PATTERNS:
        if m := pattern.search(text):
            return canonical, m.group(0)
    return None


def _extract_single_or_flag_conflict(
    result: ExtractedTechnicalSpecs,
    attr_name: str,
    candidates: List[Tuple[float, str, str, Optional[str], str]],
) -> None:
    """Apply a list of ``(value, base_unit, orig_val, orig_unit, snippet)`` safely.

    Never overwrites existing ``STRUCTURED_SPECS`` values. Flags distinct conflicting
    extracted values as ambiguous instead of picking one arbitrarily.
    """
    if not candidates:
        return

    distinct_values = {c[0] for c in candidates}
    if attr_name in result.attributes:
        existing = result.attributes[attr_name]
        if existing.source == AttributeSource.STRUCTURED_SPECS:
            if any(abs(val - float(existing.value)) > 1e-6 for val in distinct_values):
                result.ambiguous_values.append(
                    AmbiguousAttribute(
                        raw_text=candidates[0][4],
                        candidate_attributes=[attr_name],
                        reason=(
                            f"Text value differs from verified structured spec "
                            f"{attr_name}={existing.value} {existing.unit or ''}."
                        ),
                    )
                )
        return

    if len(distinct_values) > 1:
        snippets = ", ".join(dict.fromkeys(c[4] for c in candidates))
        result.ambiguous_values.append(
            AmbiguousAttribute(
                raw_text=snippets,
                candidate_attributes=[attr_name],
                reason=f"Multiple distinct values found for {attr_name}: {sorted(distinct_values)}.",
            )
        )
        return

    val, base_unit, orig_val, orig_unit, snippet = candidates[0]
    _set_attribute(
        result,
        attr_name,
        val,
        unit=base_unit,
        original_value=orig_val,
        original_unit=orig_unit,
        source=AttributeSource.TEXT_EXTRACTED,
        confidence=AttributeConfidence.HIGH,
        source_text=snippet,
    )


def _apply_thread_from_text(
    result: ExtractedTechnicalSpecs,
    text: str,
    *,
    source: AttributeSource,
) -> None:
    metric_parsed: List[Tuple[str, Optional[str]]] = []
    for m in _METRIC_THREAD_RE.finditer(text):
        if m.group(1):
            metric_parsed.append((m.group(1), m.group(2)))
        elif m.group(3):
            metric_parsed.append((m.group(3), None))

    imperial_parsed: List[Tuple[str, str]] = []
    for m in _IMPERIAL_THREAD_RE.finditer(text):
        if m.group(1) and m.group(2):
            imperial_parsed.append((m.group(1).strip(), m.group(2).upper()))
        elif m.group(3) and m.group(4):
            imperial_parsed.append((m.group(4).strip(), m.group(3).upper()))

    if len(metric_parsed) + len(imperial_parsed) > 1:
        distinct = {
            f"{size.upper()}x{pitch}" if pitch else size.upper()
            for size, pitch in metric_parsed
        } | {f"{size} {std}" for size, std in imperial_parsed}
        if len(distinct) > 1 and "thread_spec" not in result.attributes:
            result.ambiguous_values.append(
                AmbiguousAttribute(
                    raw_text=", ".join(sorted(distinct)),
                    candidate_attributes=["thread_size", "thread_pitch_mm", "thread_spec"],
                    reason="Multiple distinct thread specifications found in text.",
                )
            )
            return

    if metric_parsed:
        size_raw, pitch_raw = metric_parsed[0]
        size_norm = size_raw.upper()
        if "thread_size" not in result.attributes:
            _set_attribute(
                result,
                "thread_size",
                size_norm,
                unit=None,
                original_value=size_raw,
                original_unit=None,
                source=source,
                confidence=AttributeConfidence.HIGH,
                source_text=text,
            )
        if pitch_raw and "thread_pitch_mm" not in result.attributes:
            pitch_val = float(pitch_raw)
            _set_attribute(
                result,
                "thread_pitch_mm",
                pitch_val,
                unit="mm",
                original_value=pitch_raw,
                original_unit="mm",
                source=source,
                confidence=AttributeConfidence.HIGH,
                source_text=text,
            )
        spec_val = f"{size_norm}x{pitch_raw}" if pitch_raw else size_norm
        if "thread_spec" not in result.attributes:
            _set_attribute(
                result,
                "thread_spec",
                spec_val,
                unit=None,
                original_value=spec_val,
                original_unit=None,
                source=source,
                confidence=AttributeConfidence.HIGH,
                source_text=text,
            )
        return

    if imperial_parsed:
        size_raw, standard_raw = imperial_parsed[0]
        spec_val = f"G{size_raw}" if standard_raw == "G" else f"{size_raw} {standard_raw}"
        if "thread_size" not in result.attributes:
            _set_attribute(
                result,
                "thread_size",
                size_raw,
                unit=None,
                original_value=size_raw,
                original_unit=None,
                source=source,
                confidence=AttributeConfidence.HIGH,
                source_text=text,
            )
        if "thread_spec" not in result.attributes:
            _set_attribute(
                result,
                "thread_spec",
                spec_val,
                unit=None,
                original_value=spec_val,
                original_unit=None,
                source=source,
                confidence=AttributeConfidence.HIGH,
                source_text=text,
            )


def _extract_dimensions(
    result: ExtractedTechnicalSpecs,
    text: str,
    *,
    is_bearing_context: bool,
) -> None:
    # 1. Explicit labeled dimensions (highest precision)
    for field_name, pattern in (*_LABELED_LENGTH_PATTERNS, *_REVERSE_LABELED_LENGTH_PATTERNS):
        candidates: List[Tuple[float, str, str, Optional[str], str]] = []
        for m in pattern.finditer(text):
            conv = normalize_unit_value(m.group(1), m.group(2), "length")
            if conv is not None:
                candidates.append((conv[0], conv[1], m.group(1), conv[3], m.group(0)))
        _extract_single_or_flag_conflict(result, field_name, candidates)

    # 2. Positional 3D bearing/component triplet (e.g. 25x52x15 or 25x52x15 mm)
    triplet_match = _BEARING_TRIPLET_RE.search(text)
    if triplet_match:
        unit = triplet_match.group(4)
        if is_bearing_context or unit:
            resolved_unit = unit or "mm"
            dims = [
                normalize_unit_value(triplet_match.group(i), resolved_unit, "length")
                for i in (1, 2, 3)
            ]
            if all(d is not None for d in dims):
                target_fields = (
                    ("bore_mm", "od_mm", "width_mm")
                    if is_bearing_context
                    else ("length_mm", "width_mm", "thickness_mm")
                )
                confidence = AttributeConfidence.HIGH if unit else AttributeConfidence.MEDIUM
                for field_name, conv in zip(target_fields, dims):
                    assert conv is not None
                    if field_name not in result.attributes:
                        _set_attribute(
                            result,
                            field_name,
                            conv[0],
                            unit=conv[1],
                            original_value=conv[2],
                            original_unit=conv[3],
                            source=AttributeSource.TEXT_EXTRACTED,
                            confidence=confidence,
                            source_text=triplet_match.group(0),
                        )
        else:
            result.ambiguous_values.append(
                AmbiguousAttribute(
                    raw_text=triplet_match.group(0),
                    candidate_attributes=["length_mm", "width_mm", "height_mm", "bore_mm", "od_mm"],
                    reason="Unitless 3D dimension without bearing or unit context.",
                )
            )
        return

    # 3. Positional 2D pair (e.g. 100x50 mm) — ignore metric thread expressions like M12x1.5
    for pair_match in _GENERIC_PAIR_RE.finditer(text):
        prefix = text[max(0, pair_match.start() - 2) : pair_match.start()]
        if prefix.lower().endswith("m"):
            continue
        unit = pair_match.group(3)
        if not unit:
            result.ambiguous_values.append(
                AmbiguousAttribute(
                    raw_text=pair_match.group(0),
                    candidate_attributes=["length_mm", "width_mm", "bore_mm", "od_mm"],
                    reason="Unitless 2D measurement without explicit axis labels or unit.",
                )
            )
        else:
            d1 = normalize_unit_value(pair_match.group(1), unit, "length")
            d2 = normalize_unit_value(pair_match.group(2), unit, "length")
            if d1 and d2:
                for field_name, conv in zip(("length_mm", "width_mm"), (d1, d2)):
                    if field_name not in result.attributes:
                        _set_attribute(
                            result,
                            field_name,
                            conv[0],
                            unit=conv[1],
                            original_value=conv[2],
                            original_unit=conv[3],
                            source=AttributeSource.TEXT_EXTRACTED,
                            confidence=AttributeConfidence.MEDIUM,
                            source_text=pair_match.group(0),
                        )


def _extract_electrical_specs(result: ExtractedTechnicalSpecs, text: str) -> None:
    # Voltage ranges (e.g. 110-240V) must not collapse to a single scalar
    masked_text = text
    for m in _VOLTAGE_RANGE_RE.finditer(text):
        v1 = normalize_unit_value(m.group(1), m.group(3), "voltage")
        v2 = normalize_unit_value(m.group(2), m.group(3), "voltage")
        if v1 and v2:
            result.additional_specs["voltage_range_v"] = [v1[0], v2[0]]
            result.ambiguous_values.append(
                AmbiguousAttribute(
                    raw_text=m.group(0),
                    candidate_attributes=["voltage_v"],
                    reason="Voltage range cannot be reduced to a single scalar voltage_v.",
                )
            )
        masked_text = masked_text.replace(m.group(0), " ")

    volt_candidates: List[Tuple[float, str, str, Optional[str], str]] = []
    for m in _VOLTAGE_RE.finditer(masked_text):
        conv = normalize_unit_value(m.group(1), m.group(2), "voltage")
        if conv is not None:
            volt_candidates.append((conv[0], conv[1], m.group(1), conv[3], m.group(0)))
        unit_upper = m.group(2).upper()
        if "VAC" in unit_upper:
            result.additional_specs.setdefault("voltage_type", "AC")
        elif "VDC" in unit_upper:
            result.additional_specs.setdefault("voltage_type", "DC")
    if "voltage_range_v" not in result.additional_specs:
        _extract_single_or_flag_conflict(result, "voltage_v", volt_candidates)

    power_candidates: List[Tuple[float, str, str, Optional[str], str]] = []
    for m in _POWER_RE.finditer(text):
        conv = normalize_unit_value(m.group(1), m.group(2), "power")
        if conv is not None:
            power_candidates.append((conv[0], conv[1], m.group(1), conv[3], m.group(0)))
    _extract_single_or_flag_conflict(result, "power_w", power_candidates)

    current_candidates: List[Tuple[float, str, str, Optional[str], str]] = []
    for m in _CURRENT_RE.finditer(text):
        # Avoid matching 'm' + 'a' inside random words; regex \b handles boundary
        conv = normalize_unit_value(m.group(1), m.group(2), "current")
        if conv is not None:
            current_candidates.append((conv[0], conv[1], m.group(1), conv[3], m.group(0)))
    _extract_single_or_flag_conflict(result, "current_a", current_candidates)

    masked_freq = text
    for m in _FREQ_DUAL_RE.finditer(text):
        f1 = normalize_unit_value(m.group(1), m.group(3), "frequency")
        f2 = normalize_unit_value(m.group(2), m.group(3), "frequency")
        if f1 and f2:
            result.additional_specs["frequencies_hz"] = [f1[0], f2[0]]
            result.ambiguous_values.append(
                AmbiguousAttribute(
                    raw_text=m.group(0),
                    candidate_attributes=["frequency_hz"],
                    reason="Dual frequency rating cannot be reduced to a single scalar frequency_hz.",
                )
            )
        masked_freq = masked_freq.replace(m.group(0), " ")

    freq_candidates: List[Tuple[float, str, str, Optional[str], str]] = []
    for m in _FREQ_RE.finditer(masked_freq):
        conv = normalize_unit_value(m.group(1), m.group(2), "frequency")
        if conv is not None:
            freq_candidates.append((conv[0], conv[1], m.group(1), conv[3], m.group(0)))
    if "frequencies_hz" not in result.additional_specs:
        _extract_single_or_flag_conflict(result, "frequency_hz", freq_candidates)


def _extract_other_industrial_specs(result: ExtractedTechnicalSpecs, text: str) -> None:
    if ip_match := _IP_RATING_RE.search(text):
        result.additional_specs.setdefault("ip_rating", ip_match.group(1).upper())
    if poles_match := _POLES_RE.search(text):
        result.additional_specs.setdefault("poles", int(poles_match.group(1)))
    if rpm_match := _RPM_RE.search(text):
        result.additional_specs.setdefault("speed_rpm", float(rpm_match.group(1)))
    if pressure_match := _PRESSURE_RE.search(text):
        val = float(pressure_match.group(1))
        unit = pressure_match.group(2).lower()
        bar_factor = {"bar": 1.0, "psi": 0.0689476, "kpa": 0.01, "mpa": 10.0}[unit]
        result.additional_specs.setdefault("pressure_bar", _round_clean(val * bar_factor))


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------


def extract_technical_attributes(
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    canonical_part_number: Optional[str] = None,
    manufacturer: Optional[str] = None,
    category: Optional[str] = None,
    specs: Optional[Dict[str, Any]] = None,
) -> ExtractedTechnicalSpecs:
    """Deterministically extract and normalize technical attributes for a spare part.

    Precedence:
    1. Explicit ``specs`` JSONB values (``STRUCTURED_SPECS``) — never overwritten.
    2. Explicit ``manufacturer`` / ``canonical_part_number`` model fields (``MODEL_FIELD``).
    3. Deterministic extraction from ``name``, ``description``, and ``canonical_part_number``.
    """
    result = ExtractedTechnicalSpecs(
        source_texts={
            "name": name,
            "description": description,
            "canonical_part_number": canonical_part_number,
            "manufacturer": manufacturer,
            "category": category,
        }
    )

    if isinstance(specs, dict) and specs:
        _ingest_structured_specs(result, specs)

    # Model-level manufacturer & model number
    if "manufacturer" not in result.attributes and manufacturer:
        norm_mfg = normalize_manufacturer(manufacturer)
        if norm_mfg:
            _set_attribute(
                result,
                "manufacturer",
                norm_mfg,
                unit=None,
                original_value=manufacturer,
                original_unit=None,
                source=AttributeSource.MODEL_FIELD,
                confidence=AttributeConfidence.HIGH,
                source_text="manufacturer",
            )

    if "model_number" not in result.attributes and canonical_part_number:
        norm_pn = normalize_part_number(canonical_part_number)
        if norm_pn:
            _set_attribute(
                result,
                "model_number",
                norm_pn,
                unit=None,
                original_value=canonical_part_number,
                original_unit=None,
                source=AttributeSource.MODEL_FIELD,
                confidence=AttributeConfidence.HIGH,
                source_text="canonical_part_number",
            )

    combined_text = " ".join(
        part.strip()
        for part in (canonical_part_number, name, description)
        if isinstance(part, str) and part.strip()
    )
    if not combined_text:
        return result

    is_bearing_context = bool(
        (category and "bearing" in category.lower())
        or re.search(r"\bbearing\b|\b6[023]\d{2}\b", combined_text, re.IGNORECASE)
    )

    _extract_dimensions(result, combined_text, is_bearing_context=is_bearing_context)
    _extract_electrical_specs(result, combined_text)
    _apply_thread_from_text(result, combined_text, source=AttributeSource.TEXT_EXTRACTED)

    if "material" not in result.attributes:
        if mat := _match_material(combined_text):
            _set_attribute(
                result,
                "material",
                mat[0],
                unit=None,
                original_value=mat[1],
                original_unit=None,
                source=AttributeSource.TEXT_EXTRACTED,
                confidence=AttributeConfidence.HIGH,
                source_text=mat[1],
            )

    if "bearing_type" not in result.attributes:
        if bt := _match_bearing_type(combined_text):
            _set_attribute(
                result,
                "bearing_type",
                bt[0],
                unit=None,
                original_value=bt[1],
                original_unit=None,
                source=AttributeSource.TEXT_EXTRACTED,
                confidence=AttributeConfidence.HIGH,
                source_text=bt[1],
            )

    if "seal_type" not in result.attributes:
        if seal_match := _SEAL_CODE_RE.search(combined_text):
            seal_code = seal_match.group(1).upper()
            _set_attribute(
                result,
                "seal_type",
                seal_code,
                unit=None,
                original_value=seal_match.group(1),
                original_unit=None,
                source=AttributeSource.TEXT_EXTRACTED,
                confidence=AttributeConfidence.HIGH,
                source_text=seal_match.group(0).strip(),
            )
        else:
            for pattern, seal_code in _SEAL_PHRASE_PATTERNS:
                if m := pattern.search(combined_text):
                    _set_attribute(
                        result,
                        "seal_type",
                        seal_code,
                        unit=None,
                        original_value=m.group(0),
                        original_unit=None,
                        source=AttributeSource.TEXT_EXTRACTED,
                        confidence=AttributeConfidence.MEDIUM,
                        source_text=m.group(0),
                    )
                    break

    if "manufacturer" not in result.attributes:
        upper_text = combined_text.upper()
        for oem in _KNOWN_OEMS:
            if re.search(rf"\b{re.escape(oem)}\b", upper_text):
                _set_attribute(
                    result,
                    "manufacturer",
                    oem,
                    unit=None,
                    original_value=oem,
                    original_unit=None,
                    source=AttributeSource.TEXT_EXTRACTED,
                    confidence=AttributeConfidence.MEDIUM,
                    source_text="text",
                )
                break

    if "model_number" not in result.attributes:
        if model_match := _MODEL_LABELED_RE.search(combined_text):
            if norm_model := normalize_part_number(model_match.group(1)):
                _set_attribute(
                    result,
                    "model_number",
                    norm_model,
                    unit=None,
                    original_value=model_match.group(1),
                    original_unit=None,
                    source=AttributeSource.TEXT_EXTRACTED,
                    confidence=AttributeConfidence.HIGH,
                    source_text=model_match.group(0),
                )

    _extract_other_industrial_specs(result, combined_text)
    return result
