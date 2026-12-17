# PartSync — Technical Compatibility Classification

**Module:** `backend/app/modules/compatibility/` (`schemas.py`, `service.py`)  
**Scope:** Checkpoint 4.6 — Deterministic, explainable compatibility classification using normalized technical attributes from Checkpoint 4.5 (`attributes.py`).

---

## 1. Compatibility Classifications

Every candidate comparison (`classify_compatibility`, `compare_parts`) returns a `CompatibilityResult` containing one of four classifications:

| Classification | Meaning | Engineering Validation |
|---|---|---|
| `EXACT` | Verified canonical part identity **or** sufficiently verified identical specifications across compatible categories with **zero** conflicts, **zero** blocking missing specs, and **zero** ambiguities. | `requires_engineering_validation = False` |
| `POTENTIAL_ALTERNATIVE` | Zero `CRITICAL` conflicts, at least 2 matching technical specs including at least 1 core fit/electrical/thread spec, but has `WARNING` differences (e.g., `seal_type` `2RS` vs `ZZ`, `material`, `ip_rating`), missing attributes, or ambiguous ranges. | `requires_engineering_validation = True` |
| `RELATED` | Zero `CRITICAL` conflicts, but insufficient technical evidence to verify interchangeability (e.g., missing critical specs or descriptive/category similarity only). | `requires_engineering_validation = True` |
| `INCOMPATIBLE` | One or more confirmed `CRITICAL` technical conflicts (or incompatible engineering units). Never hidden by high text similarity. | `requires_engineering_validation = True` |

---

## 2. Attribute Comparison & Conflict Severity

- **Zero Invented Tolerances:** All `CompatibilityConfig` tolerances default to `0.0` (only `1e-6` IEEE-754 float epsilon is used for converted base units such as `2.5 cm` → `25.0 mm`). A `25.0 mm` bore vs `1 inch` (`25.4 mm`) is `INCOMPATIBLE` unless a caller explicitly configures `dimension_tolerance_mm`.
- **Unit Safety:** Numeric attributes compare only when both normalized `.unit` values match; incompatible units trigger a `CRITICAL` conflict.
- **No Null Equality:** Two missing (`None`) attributes are never counted as a match.
- **`CRITICAL` Conflicts (`INCOMPATIBLE`):**
  - Dimensions: `bore_mm`, `od_mm`, `length_mm`, `width_mm`, `height_mm`, `thickness_mm`
  - Electrical: `voltage_v`, `voltage_type` (`AC` vs `DC`), `power_w`, `current_a`, `frequency_hz`, `poles`
  - Threads: `thread_size`, `thread_pitch_mm`, and conflicting thread series/standards (`thread_spec`: e.g., `BSP` vs `NPT`, `UNC` vs `METRIC`). Omitted pitch on one side (e.g., `M12` vs `M12x1.5`) is reported as a missing critical attribute rather than a synthetic conflict.
  - Component geometry & safety: `bearing_type`, underrated `pressure_bar`, and large `speed_rpm` divergence (`>15%`).
- **`WARNING` Conflicts (block `EXACT`, allow `POTENTIAL_ALTERNATIVE`):**
  - `seal_type` (e.g., `2RS` rubber seal vs `ZZ` metal shield)
  - `material` (e.g., `CHROME_STEEL` vs `STAINLESS_STEEL_304`)
  - `ip_rating`, higher `pressure_bar`, minor `speed_rpm` variance (`<=15%`).
- **Informational Differences:** OEM `manufacturer` differences are disclosed in `informational_differences` and do not alone trigger technical incompatibility or count as technical matches.

---

## 3. Ranges, Ambiguities & Explainability

- Multi-valued or ambiguous specs surfaced by `attributes.py` (such as `"24V coil, 230V contact"`, unitless `"100x50"`, `"110-240VAC"`, or `"50/60Hz"`) are recorded in `ambiguous_attributes` and always prevent `EXACT`.
- When a scalar target voltage/frequency is compared against an explicit range (`voltage_range_v`) or dual rating (`frequencies_hz`), values outside the range are marked `INCOMPATIBLE` (`CRITICAL`), while values inside the range are flagged in `ambiguous_attributes` as requiring engineering verification.
- Every `CompatibilityResult` includes `summary`, `decision_reasons`, `matching_attributes`, `conflicting_attributes`, `missing_attributes`, `ambiguous_attributes`, and `informational_differences`.

---

## 4. Known Limitations

- Compatibility logic does not evaluate application-specific dynamic load ratings, thermal derating curves, chemical compatibility matrices, or physical mounting clearances beyond extracted specifications. `POTENTIAL_ALTERNATIVE` candidates always require qualified engineering review before procurement or substitution.
