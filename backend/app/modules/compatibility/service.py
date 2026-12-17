"""Deterministic technical compatibility comparison and classification service.

Consumes ``ExtractedTechnicalSpecs`` from Checkpoint 4.5 and classifies each
candidate part into ``EXACT``, ``POTENTIAL_ALTERNATIVE``, ``RELATED``, or
``INCOMPATIBLE`` with structured, engineering-safe explanations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

from app.modules.compatibility.schemas import (
    AmbiguousSpecFinding,
    CompatibilityClassification,
    CompatibilityConfidence,
    CompatibilityConfig,
    CompatibilityResult,
    ConflictSeverity,
    ConflictingAttribute,
    MatchingAttribute,
    MissingAttribute,
)
from app.modules.normalization.attributes import (
    AttributeConfidence,
    AttributeSource,
    ExtractedTechnicalSpecs,
    NormalizedAttribute,
    extract_technical_attributes,
)
from app.modules.normalization.models import Part
from app.modules.normalization.rules import normalize_part_number

# IEEE-754 rounding tolerance for normalized unit conversions (e.g., 1 inch -> 25.4 mm),
# NOT an engineering dimensional tolerance.
_FLOAT_EPSILON = 1e-6

# Attributes that define core physical fit, electrical compatibility, or mating geometry.
_CORE_CRITICAL_ATTRIBUTES: Set[str] = {
    "bore_mm",
    "od_mm",
    "length_mm",
    "width_mm",
    "height_mm",
    "thickness_mm",
    "voltage_v",
    "voltage_type",
    "frequency_hz",
    "power_w",
    "current_a",
    "thread_size",
    "thread_pitch_mm",
    "thread_series",
    "bearing_type",
    "poles",
}


@dataclass(frozen=True)
class _NumericSpecRule:
    name: str
    unit: str
    importance: Literal["CRITICAL", "IMPORTANT", "OPTIONAL"]
    severity: ConflictSeverity
    tolerance_kind: Literal["none", "abs", "ratio"]
    tolerance_field: Optional[str] = None


_NUMERIC_COMPARE_RULES: Tuple[_NumericSpecRule, ...] = (
    _NumericSpecRule("bore_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "dimension_tolerance_mm"),
    _NumericSpecRule("od_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "dimension_tolerance_mm"),
    _NumericSpecRule("length_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "dimension_tolerance_mm"),
    _NumericSpecRule("width_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "dimension_tolerance_mm"),
    _NumericSpecRule("height_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "dimension_tolerance_mm"),
    _NumericSpecRule("thickness_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "dimension_tolerance_mm"),
    _NumericSpecRule("voltage_v", "V", "CRITICAL", ConflictSeverity.CRITICAL, "ratio", "voltage_tolerance_ratio"),
    _NumericSpecRule("power_w", "W", "CRITICAL", ConflictSeverity.CRITICAL, "ratio", "power_tolerance_ratio"),
    _NumericSpecRule("current_a", "A", "CRITICAL", ConflictSeverity.CRITICAL, "ratio", "current_tolerance_ratio"),
    _NumericSpecRule("frequency_hz", "Hz", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "frequency_tolerance_hz"),
)


def _format_original(attr: Optional[NormalizedAttribute]) -> Optional[str]:
    if attr is None or attr.original_value is None:
        return None
    val_str = str(attr.original_value)
    if attr.original_unit and attr.original_unit.lower() not in val_str.lower():
        return f"{val_str} {attr.original_unit}"
    return val_str


def _extract_thread_series(thread_spec: Optional[str], thread_size: Optional[str]) -> Optional[str]:
    """Identify thread standard/series without letting missing pitch create false conflicts."""
    if thread_spec:
        upper = thread_spec.upper().strip()
        for series in ("BSPT", "BSP", "NPT", "UNC", "UNF"):
            if re.search(rf"\b{series}\b", upper):
                return series
        if upper.startswith("G") and len(upper) > 1 and upper[1].isdigit():
            return "BSPP_G"
        if re.match(r"^M\d+", upper):
            return "METRIC"
    if thread_size and thread_size.upper().startswith("M"):
        return "METRIC"
    return None


def _are_categories_compatible(target_cat: Optional[str], candidate_cat: Optional[str]) -> bool:
    if not target_cat or not candidate_cat:
        return True
    t_tokens = {tok.rstrip("s") for tok in re.findall(r"[a-z0-9]+", target_cat.lower())}
    c_tokens = {tok.rstrip("s") for tok in re.findall(r"[a-z0-9]+", candidate_cat.lower())}
    if not t_tokens or not c_tokens:
        return True
    return bool(t_tokens & c_tokens)


def _compare_numeric_attribute(
    rule: _NumericSpecRule,
    target_val: Optional[float],
    candidate_val: Optional[float],
    target_attr: Optional[NormalizedAttribute],
    candidate_attr: Optional[NormalizedAttribute],
    config: CompatibilityConfig,
    matching: List[MatchingAttribute],
    conflicting: List[ConflictingAttribute],
    missing: List[MissingAttribute],
) -> None:
    if target_val is None and candidate_val is None:
        return

    if target_val is None:
        missing.append(
            MissingAttribute(
                attribute=rule.name,
                missing_on="TARGET",
                importance=rule.importance,
                present_value=candidate_val,
                unit=candidate_attr.unit if candidate_attr else rule.unit,
            )
        )
        return

    if candidate_val is None:
        missing.append(
            MissingAttribute(
                attribute=rule.name,
                missing_on="CANDIDATE",
                importance=rule.importance,
                present_value=target_val,
                unit=target_attr.unit if target_attr else rule.unit,
            )
        )
        return

    t_unit = target_attr.unit if target_attr and target_attr.unit else rule.unit
    c_unit = candidate_attr.unit if candidate_attr and candidate_attr.unit else rule.unit
    if t_unit != c_unit:
        conflicting.append(
            ConflictingAttribute(
                attribute=rule.name,
                target_value=f"{target_val} {t_unit}",
                candidate_value=f"{candidate_val} {c_unit}",
                unit=None,
                severity=rule.severity,
                reason=f"Incompatible or unconvertible units for {rule.name} ({t_unit} vs {c_unit}).",
            )
        )
        return

    configured_tol = getattr(config, rule.tolerance_field) if rule.tolerance_field else 0.0
    diff = abs(target_val - candidate_val)
    allowed_diff = _FLOAT_EPSILON
    tol_applied: Optional[float] = None
    if configured_tol > 0.0:
        if rule.tolerance_kind == "abs":
            allowed_diff = max(allowed_diff, configured_tol)
            tol_applied = configured_tol
        elif rule.tolerance_kind == "ratio":
            allowed_diff = max(allowed_diff, abs(target_val) * configured_tol)
            tol_applied = configured_tol

    if diff <= allowed_diff:
        matching.append(
            MatchingAttribute(
                attribute=rule.name,
                target_value=target_val,
                candidate_value=candidate_val,
                unit=t_unit,
                target_original=_format_original(target_attr),
                candidate_original=_format_original(candidate_attr),
                tolerance_applied=tol_applied if diff > _FLOAT_EPSILON else None,
            )
        )
    else:
        conflicting.append(
            ConflictingAttribute(
                attribute=rule.name,
                target_value=target_val,
                candidate_value=candidate_val,
                unit=t_unit,
                severity=rule.severity,
                reason=(
                    f"{rule.name} mismatch: target {target_val} {t_unit} vs "
                    f"candidate {candidate_val} {c_unit}."
                ),
            )
        )


def _compare_discrete_attribute(
    name: str,
    target_val: Optional[str],
    candidate_val: Optional[str],
    target_attr: Optional[NormalizedAttribute],
    candidate_attr: Optional[NormalizedAttribute],
    importance: Literal["CRITICAL", "IMPORTANT", "OPTIONAL"],
    severity: ConflictSeverity,
    conflict_note: str,
    matching: List[MatchingAttribute],
    conflicting: List[ConflictingAttribute],
    missing: List[MissingAttribute],
) -> None:
    if target_val is None and candidate_val is None:
        return
    if target_val is None:
        missing.append(
            MissingAttribute(
                attribute=name,
                missing_on="TARGET",
                importance=importance,
                present_value=candidate_val,
            )
        )
        return
    if candidate_val is None:
        missing.append(
            MissingAttribute(
                attribute=name,
                missing_on="CANDIDATE",
                importance=importance,
                present_value=target_val,
            )
        )
        return
    if target_val == candidate_val:
        matching.append(
            MatchingAttribute(
                attribute=name,
                target_value=target_val,
                candidate_value=candidate_val,
                target_original=_format_original(target_attr),
                candidate_original=_format_original(candidate_attr),
            )
        )
    else:
        conflicting.append(
            ConflictingAttribute(
                attribute=name,
                target_value=target_val,
                candidate_value=candidate_val,
                severity=severity,
                reason=f"{name} differs ({target_val} vs {candidate_val}): {conflict_note}",
            )
        )


def _check_voltage_range_or_frequency_set(
    target: ExtractedTechnicalSpecs,
    candidate: ExtractedTechnicalSpecs,
    matching: List[MatchingAttribute],
    conflicting: List[ConflictingAttribute],
    missing: List[MissingAttribute],
    ambiguous: List[AmbiguousSpecFinding],
    config: CompatibilityConfig,
) -> None:
    """Handle scalar vs range voltage (`110-240V`) and dual frequency (`50/60Hz`)."""
    t_range = target.additional_specs.get("voltage_range_v")
    c_range = candidate.additional_specs.get("voltage_range_v")

    if target.voltage_v is not None or candidate.voltage_v is not None:
        # Check if one side has an explicit range and the other has a scalar voltage
        if target.voltage_v is not None and candidate.voltage_v is None and isinstance(c_range, list) and len(c_range) == 2:
            low, high = float(c_range[0]), float(c_range[1])
            if low - _FLOAT_EPSILON <= target.voltage_v <= high + _FLOAT_EPSILON:
                ambiguous.append(
                    AmbiguousSpecFinding(
                        side="CANDIDATE",
                        raw_text=f"{low:g}-{high:g}V",
                        candidate_attributes=["voltage_v"],
                        reason=f"Target {target.voltage_v:g} V falls within candidate range {low:g}-{high:g} V; engineering verification required.",
                    )
                )
            else:
                conflicting.append(
                    ConflictingAttribute(
                        attribute="voltage_v",
                        target_value=target.voltage_v,
                        candidate_value=f"{low:g}-{high:g} V",
                        unit="V",
                        severity=ConflictSeverity.CRITICAL,
                        reason=f"Target voltage {target.voltage_v:g} V is outside candidate supported range {low:g}-{high:g} V.",
                    )
                )
        elif candidate.voltage_v is not None and target.voltage_v is None and isinstance(t_range, list) and len(t_range) == 2:
            low, high = float(t_range[0]), float(t_range[1])
            if low - _FLOAT_EPSILON <= candidate.voltage_v <= high + _FLOAT_EPSILON:
                ambiguous.append(
                    AmbiguousSpecFinding(
                        side="TARGET",
                        raw_text=f"{low:g}-{high:g}V",
                        candidate_attributes=["voltage_v"],
                        reason=f"Candidate {candidate.voltage_v:g} V falls within target range {low:g}-{high:g} V; engineering verification required.",
                    )
                )
            else:
                conflicting.append(
                    ConflictingAttribute(
                        attribute="voltage_v",
                        target_value=f"{low:g}-{high:g} V",
                        candidate_value=candidate.voltage_v,
                        unit="V",
                        severity=ConflictSeverity.CRITICAL,
                        reason=f"Candidate voltage {candidate.voltage_v:g} V is outside target range {low:g}-{high:g} V.",
                    )
                )
        else:
            _compare_numeric_attribute(
                _NumericSpecRule("voltage_v", "V", "CRITICAL", ConflictSeverity.CRITICAL, "ratio", "voltage_tolerance_ratio"),
                target.voltage_v,
                candidate.voltage_v,
                target.attributes.get("voltage_v"),
                candidate.attributes.get("voltage_v"),
                config,
                matching,
                conflicting,
                missing,
            )

    # Dual-frequency checks (`50/60Hz`)
    t_freqs = target.additional_specs.get("frequencies_hz")
    c_freqs = candidate.additional_specs.get("frequencies_hz")
    if target.frequency_hz is not None or candidate.frequency_hz is not None:
        if target.frequency_hz is not None and candidate.frequency_hz is None and isinstance(c_freqs, list) and c_freqs:
            if any(abs(float(f) - target.frequency_hz) <= _FLOAT_EPSILON for f in c_freqs):
                ambiguous.append(
                    AmbiguousSpecFinding(
                        side="CANDIDATE",
                        raw_text="/".join(f"{float(f):g}" for f in c_freqs) + "Hz",
                        candidate_attributes=["frequency_hz"],
                        reason=f"Candidate supports dual frequencies ({c_freqs}) covering {target.frequency_hz:g} Hz; engineering verification required.",
                    )
                )
            else:
                conflicting.append(
                    ConflictingAttribute(
                        attribute="frequency_hz",
                        target_value=target.frequency_hz,
                        candidate_value=c_freqs,
                        unit="Hz",
                        severity=ConflictSeverity.CRITICAL,
                        reason=f"Target frequency {target.frequency_hz:g} Hz not in candidate ratings {c_freqs}.",
                    )
                )
        elif candidate.frequency_hz is not None and target.frequency_hz is None and isinstance(t_freqs, list) and t_freqs:
            if any(abs(float(f) - candidate.frequency_hz) <= _FLOAT_EPSILON for f in t_freqs):
                ambiguous.append(
                    AmbiguousSpecFinding(
                        side="TARGET",
                        raw_text="/".join(f"{float(f):g}" for f in t_freqs) + "Hz",
                        candidate_attributes=["frequency_hz"],
                        reason=f"Target supports dual frequencies ({t_freqs}) covering {candidate.frequency_hz:g} Hz; engineering verification required.",
                    )
                )
            else:
                conflicting.append(
                    ConflictingAttribute(
                        attribute="frequency_hz",
                        target_value=t_freqs,
                        candidate_value=candidate.frequency_hz,
                        unit="Hz",
                        severity=ConflictSeverity.CRITICAL,
                        reason=f"Candidate frequency {candidate.frequency_hz:g} Hz not in target ratings {t_freqs}.",
                    )
                )
        else:
            _compare_numeric_attribute(
                _NumericSpecRule("frequency_hz", "Hz", "CRITICAL", ConflictSeverity.CRITICAL, "abs", "frequency_tolerance_hz"),
                target.frequency_hz,
                candidate.frequency_hz,
                target.attributes.get("frequency_hz"),
                candidate.attributes.get("frequency_hz"),
                config,
                matching,
                conflicting,
                missing,
            )


def _compare_additional_specs(
    target: ExtractedTechnicalSpecs,
    candidate: ExtractedTechnicalSpecs,
    config: CompatibilityConfig,
    matching: List[MatchingAttribute],
    conflicting: List[ConflictingAttribute],
    missing: List[MissingAttribute],
) -> None:
    _compare_discrete_attribute(
        "voltage_type",
        target.additional_specs.get("voltage_type"),
        candidate.additional_specs.get("voltage_type"),
        None,
        None,
        "CRITICAL",
        ConflictSeverity.CRITICAL,
        "AC vs DC supply is electrically incompatible.",
        matching,
        conflicting,
        missing,
    )

    t_poles = target.additional_specs.get("poles")
    c_poles = candidate.additional_specs.get("poles")
    if t_poles is not None or c_poles is not None:
        _compare_discrete_attribute(
            "poles",
            str(t_poles) if t_poles is not None else None,
            str(c_poles) if c_poles is not None else None,
            None,
            None,
            "CRITICAL",
            ConflictSeverity.CRITICAL,
            "Motor pole count determines synchronous speed and electrical drive characteristics.",
            matching,
            conflicting,
            missing,
        )

    _compare_discrete_attribute(
        "ip_rating",
        target.additional_specs.get("ip_rating"),
        candidate.additional_specs.get("ip_rating"),
        None,
        None,
        "IMPORTANT",
        ConflictSeverity.WARNING,
        "Ingress protection rating differs; environmental suitability must be validated.",
        matching,
        conflicting,
        missing,
    )

    # Pressure comparison: strictly lower candidate rating is CRITICAL
    t_press = target.additional_specs.get("pressure_bar")
    c_press = candidate.additional_specs.get("pressure_bar")
    if t_press is not None and c_press is not None:
        diff = abs(float(t_press) - float(c_press))
        allowed = max(_FLOAT_EPSILON, float(t_press) * config.pressure_tolerance_ratio)
        if diff <= allowed:
            matching.append(
                MatchingAttribute(
                    attribute="pressure_bar",
                    target_value=t_press,
                    candidate_value=c_press,
                    unit="bar",
                )
            )
        else:
            is_underrated = float(c_press) < float(t_press) - allowed
            conflicting.append(
                ConflictingAttribute(
                    attribute="pressure_bar",
                    target_value=t_press,
                    candidate_value=c_press,
                    unit="bar",
                    severity=ConflictSeverity.CRITICAL if is_underrated else ConflictSeverity.WARNING,
                    reason=(
                        f"Candidate pressure rating ({c_press} bar) is below target ({t_press} bar)."
                        if is_underrated
                        else f"Candidate pressure rating ({c_press} bar) exceeds target ({t_press} bar); engineering validation advised."
                    ),
                )
            )
    elif t_press is not None or c_press is not None:
        missing.append(
            MissingAttribute(
                attribute="pressure_bar",
                missing_on="CANDIDATE" if c_press is None else "TARGET",
                importance="IMPORTANT",
                present_value=t_press if c_press is None else c_press,
                unit="bar",
            )
        )

    # Speed RPM comparison
    t_rpm = target.additional_specs.get("speed_rpm")
    c_rpm = candidate.additional_specs.get("speed_rpm")
    if t_rpm is not None and c_rpm is not None:
        diff = abs(float(t_rpm) - float(c_rpm))
        allowed = max(_FLOAT_EPSILON, float(t_rpm) * config.speed_rpm_tolerance_ratio)
        if diff <= allowed:
            matching.append(
                MatchingAttribute(
                    attribute="speed_rpm",
                    target_value=t_rpm,
                    candidate_value=c_rpm,
                    unit="rpm",
                )
            )
        else:
            # Major speed discrepancy (>15%) is treated as critical mechanical/drive conflict
            rel_diff = diff / max(float(t_rpm), 1.0)
            conflicting.append(
                ConflictingAttribute(
                    attribute="speed_rpm",
                    target_value=t_rpm,
                    candidate_value=c_rpm,
                    unit="rpm",
                    severity=ConflictSeverity.CRITICAL if rel_diff > 0.15 else ConflictSeverity.WARNING,
                    reason=f"Rotational speed differs ({t_rpm} rpm vs {c_rpm} rpm).",
                )
            )
    elif t_rpm is not None or c_rpm is not None:
        missing.append(
            MissingAttribute(
                attribute="speed_rpm",
                missing_on="CANDIDATE" if c_rpm is None else "TARGET",
                importance="OPTIONAL",
                present_value=t_rpm if c_rpm is None else c_rpm,
                unit="rpm",
            )
        )


def _has_verified_provenance(attr: Optional[NormalizedAttribute]) -> bool:
    if attr is None:
        return False
    if attr.source == AttributeSource.STRUCTURED_SPECS:
        return True
    return attr.confidence == AttributeConfidence.HIGH


def classify_compatibility(
    target: ExtractedTechnicalSpecs,
    candidate: ExtractedTechnicalSpecs,
    *,
    target_category: Optional[str] = None,
    candidate_category: Optional[str] = None,
    same_canonical_identity: bool = False,
    text_similarity: Optional[float] = None,
    config: Optional[CompatibilityConfig] = None,
) -> CompatibilityResult:
    """Compare normalized specifications and classify part compatibility safely."""
    cfg = config or CompatibilityConfig()
    matching: List[MatchingAttribute] = []
    conflicting: List[ConflictingAttribute] = []
    missing: List[MissingAttribute] = []
    ambiguous: List[AmbiguousSpecFinding] = []
    info_diffs: List[str] = []

    for item in target.ambiguous_values:
        ambiguous.append(
            AmbiguousSpecFinding(
                side="TARGET",
                raw_text=item.raw_text,
                candidate_attributes=list(item.candidate_attributes),
                reason=item.reason,
            )
        )
    for item in candidate.ambiguous_values:
        ambiguous.append(
            AmbiguousSpecFinding(
                side="CANDIDATE",
                raw_text=item.raw_text,
                candidate_attributes=list(item.candidate_attributes),
                reason=item.reason,
            )
        )

    # 1. Numeric dimensions + power + current (voltage and frequency handled with range/dual support)
    for rule in _NUMERIC_COMPARE_RULES:
        if rule.name in ("voltage_v", "frequency_hz"):
            continue
        _compare_numeric_attribute(
            rule,
            getattr(target, rule.name),
            getattr(candidate, rule.name),
            target.attributes.get(rule.name),
            candidate.attributes.get(rule.name),
            cfg,
            matching,
            conflicting,
            missing,
        )

    _check_voltage_range_or_frequency_set(
        target, candidate, matching, conflicting, missing, ambiguous, cfg
    )

    # 2. Thread compatibility (size, pitch, series/standard)
    _compare_discrete_attribute(
        "thread_size",
        target.thread_size,
        candidate.thread_size,
        target.attributes.get("thread_size"),
        candidate.attributes.get("thread_size"),
        "CRITICAL",
        ConflictSeverity.CRITICAL,
        "Nominal thread diameter differs and will not mate.",
        matching,
        conflicting,
        missing,
    )
    _compare_numeric_attribute(
        _NumericSpecRule("thread_pitch_mm", "mm", "CRITICAL", ConflictSeverity.CRITICAL, "none", None),
        target.thread_pitch_mm,
        candidate.thread_pitch_mm,
        target.attributes.get("thread_pitch_mm"),
        candidate.attributes.get("thread_pitch_mm"),
        cfg,
        matching,
        conflicting,
        missing,
    )
    t_series = _extract_thread_series(target.thread_spec, target.thread_size)
    c_series = _extract_thread_series(candidate.thread_spec, candidate.thread_size)
    if t_series and c_series and t_series != c_series:
        conflicting.append(
            ConflictingAttribute(
                attribute="thread_spec",
                target_value=target.thread_spec or t_series,
                candidate_value=candidate.thread_spec or c_series,
                severity=ConflictSeverity.CRITICAL,
                reason=f"Thread standard/series mismatch ({t_series} vs {c_series}); thread forms are not interchangeable.",
            )
        )

    # 3. Mechanical types, seals, materials
    _compare_discrete_attribute(
        "bearing_type",
        target.bearing_type,
        candidate.bearing_type,
        target.attributes.get("bearing_type"),
        candidate.attributes.get("bearing_type"),
        "CRITICAL",
        ConflictSeverity.CRITICAL,
        "Bearing geometry and load-carrying design differ.",
        matching,
        conflicting,
        missing,
    )
    _compare_discrete_attribute(
        "seal_type",
        target.seal_type,
        candidate.seal_type,
        target.attributes.get("seal_type"),
        candidate.attributes.get("seal_type"),
        "IMPORTANT",
        ConflictSeverity.WARNING,
        "Sealing/shielding differs; operating environment suitability must be validated.",
        matching,
        conflicting,
        missing,
    )
    _compare_discrete_attribute(
        "material",
        target.material,
        candidate.material,
        target.attributes.get("material"),
        candidate.attributes.get("material"),
        "IMPORTANT",
        ConflictSeverity.WARNING,
        "Material specification differs; corrosion, temperature, and load suitability must be validated.",
        matching,
        conflicting,
        missing,
    )

    # 4. Additional industrial attributes
    _compare_additional_specs(target, candidate, cfg, matching, conflicting, missing)

    # Informational OEM difference (kept separate from engineering fit unless explicitly constrained)
    if target.manufacturer and candidate.manufacturer and target.manufacturer != candidate.manufacturer:
        info_diffs.append(f"Manufacturer differs ({target.manufacturer} vs {candidate.manufacturer}).")

    # Determine categories & decision factors
    critical_conflicts = [c for c in conflicting if c.severity == ConflictSeverity.CRITICAL]
    warning_conflicts = [c for c in conflicting if c.severity == ConflictSeverity.WARNING]
    blocking_missing = [m for m in missing if m.importance in ("CRITICAL", "IMPORTANT")]
    categories_ok = _are_categories_compatible(target_category, candidate_category)
    if not categories_ok:
        info_diffs.append(f"Category differs ({target_category} vs {candidate_category}).")

    verified_high_matches = [
        m
        for m in matching
        if (
            m.attribute in target.attributes
            and m.attribute in candidate.attributes
            and _has_verified_provenance(target.attributes.get(m.attribute))
            and _has_verified_provenance(candidate.attributes.get(m.attribute))
        )
        or (
            m.attribute in ("voltage_type", "poles", "ip_rating", "pressure_bar", "speed_rpm")
            and not ambiguous
        )
    ]

    core_matches = [m for m in matching if m.attribute in _CORE_CRITICAL_ATTRIBUTES]
    reasons: List[str] = []

    if critical_conflicts:
        classification = CompatibilityClassification.INCOMPATIBLE
        confidence = CompatibilityConfidence.HIGH
        requires_validation = True
        conflict_names = ", ".join(c.attribute for c in critical_conflicts)
        summary = f"Incompatible: confirmed critical technical conflict(s) on {conflict_names}."
        reasons.append(f"Confirmed critical conflict(s): {conflict_names}.")
        if text_similarity is not None and text_similarity >= 0.7:
            reasons.append(
                f"High text similarity ({text_similarity:.2f}) was overridden by confirmed technical conflicts."
            )

    elif same_canonical_identity and not warning_conflicts and not blocking_missing and not ambiguous:
        classification = CompatibilityClassification.EXACT
        confidence = CompatibilityConfidence.HIGH
        requires_validation = False
        summary = "Exact match: confirmed canonical part identity with no technical conflicts."
        reasons.append("Candidate shares verified canonical part identity with target.")

    elif (
        not warning_conflicts
        and not blocking_missing
        and not ambiguous
        and categories_ok
        and len(verified_high_matches) >= cfg.min_exact_verified_attributes
        and len(matching) >= cfg.min_exact_verified_attributes
    ):
        classification = CompatibilityClassification.EXACT
        confidence = CompatibilityConfidence.HIGH
        requires_validation = False
        matched_names = ", ".join(m.attribute for m in matching)
        summary = (
            f"Exact match: {len(matching)} verified normalized specification(s) match cleanly "
            f"({matched_names}) with no conflicts or missing critical specs."
        )
        reasons.append(
            f"All {len(matching)} compared technical attributes match with high/structured provenance and zero conflicts."
        )
        if info_diffs:
            reasons.extend(info_diffs)

    elif len(matching) >= cfg.min_alternative_matching_attributes and len(core_matches) >= 1 and categories_ok:
        classification = CompatibilityClassification.POTENTIAL_ALTERNATIVE
        confidence = (
            CompatibilityConfidence.MEDIUM
            if (warning_conflicts or blocking_missing or ambiguous)
            else CompatibilityConfidence.MEDIUM
        )
        requires_validation = True
        matched_desc = ", ".join(m.attribute for m in matching)
        caveats: List[str] = []
        if warning_conflicts:
            caveats.append("differences on " + ", ".join(c.attribute for c in warning_conflicts))
        if blocking_missing:
            caveats.append("missing " + ", ".join(sorted({m.attribute for m in blocking_missing})))
        if ambiguous:
            caveats.append("ambiguous spec(s) requiring verification")
        caveat_text = "; ".join(caveats) if caveats else "unverified full interchangeability"
        summary = (
            f"Potential alternative: matching {matched_desc}, but engineering validation is required "
            f"due to {caveat_text}."
        )
        reasons.append(f"Matching core attributes: {matched_desc}.")
        if warning_conflicts:
            reasons.append("Non-critical differences require engineering sign-off: " + ", ".join(c.reason for c in warning_conflicts))
        if blocking_missing:
            reasons.append(
                "Missing technical attributes reduce confidence: "
                + ", ".join(f"{m.attribute} ({m.missing_on.lower()})" for m in blocking_missing)
            )
        if ambiguous:
            reasons.append("Ambiguous or multi-valued specifications must be verified by an engineer.")
        reasons.append("Engineering validation is required before substitution.")

    else:
        classification = CompatibilityClassification.RELATED
        confidence = CompatibilityConfidence.LOW
        requires_validation = True
        if not matching:
            summary = (
                "Related part: insufficient normalized technical attributes to establish compatibility; "
                "cannot assume interchangeability from text similarity alone."
            )
            reasons.append("Zero verified normalized technical attributes matched.")
        else:
            summary = (
                f"Related part: only {len(matching)} technical attribute(s) matched with critical "
                f"specifications missing or unverified; engineering validation required."
            )
            reasons.append(
                "Insufficient verified specification coverage to classify as Exact or Potential Alternative."
            )
        if blocking_missing:
            reasons.append(
                "Missing specifications: "
                + ", ".join(f"{m.attribute} ({m.missing_on.lower()})" for m in blocking_missing)
            )
        if warning_conflicts:
            reasons.append("Differing attributes: " + ", ".join(c.attribute for c in warning_conflicts))
        if ambiguous:
            reasons.append("Ambiguous measurements detected; cannot confirm technical fit.")

    return CompatibilityResult(
        classification=classification,
        confidence=confidence,
        requires_engineering_validation=requires_validation,
        same_canonical_identity=same_canonical_identity,
        summary=summary,
        decision_reasons=reasons,
        matching_attributes=matching,
        conflicting_attributes=conflicting,
        missing_attributes=missing,
        ambiguous_attributes=ambiguous,
        informational_differences=info_diffs,
        target_specs=target,
        candidate_specs=candidate,
    )


def _is_alias_between(part_a: Part, part_b: Part) -> bool:
    norm_a = normalize_part_number(part_a.canonical_part_number)
    norm_b = normalize_part_number(part_b.canonical_part_number)
    if norm_a and norm_b:
        a_aliases = {normalize_part_number(a.alias_part_number) for a in getattr(part_a, "aliases", []) or []}
        b_aliases = {normalize_part_number(a.alias_part_number) for a in getattr(part_b, "aliases", []) or []}
        if norm_b in a_aliases or norm_a in b_aliases:
            return True
    return False


def compare_parts(
    target_part: Part,
    candidate_part: Part,
    *,
    text_similarity: Optional[float] = None,
    config: Optional[CompatibilityConfig] = None,
) -> CompatibilityResult:
    """Extract normalized specs for two ``Part`` models and classify compatibility."""
    target_specs = extract_technical_attributes(
        name=target_part.name,
        description=target_part.description,
        canonical_part_number=target_part.canonical_part_number,
        manufacturer=target_part.manufacturer,
        category=target_part.category,
        specs=target_part.specs if isinstance(target_part.specs, dict) else None,
    )
    candidate_specs = extract_technical_attributes(
        name=candidate_part.name,
        description=candidate_part.description,
        canonical_part_number=candidate_part.canonical_part_number,
        manufacturer=candidate_part.manufacturer,
        category=candidate_part.category,
        specs=candidate_part.specs if isinstance(candidate_part.specs, dict) else None,
    )

    same_id = (
        target_part.id is not None
        and candidate_part.id is not None
        and target_part.id == candidate_part.id
    )
    same_canonical_pn = (
        normalize_part_number(target_part.canonical_part_number) is not None
        and normalize_part_number(target_part.canonical_part_number)
        == normalize_part_number(candidate_part.canonical_part_number)
        and (
            not target_part.manufacturer
            or not candidate_part.manufacturer
            or target_specs.manufacturer == candidate_specs.manufacturer
        )
    )
    same_identity = bool(same_id or same_canonical_pn or _is_alias_between(target_part, candidate_part))

    return classify_compatibility(
        target_specs,
        candidate_specs,
        target_category=target_part.category,
        candidate_category=candidate_part.category,
        same_canonical_identity=same_identity,
        text_similarity=text_similarity,
        config=config,
    )
