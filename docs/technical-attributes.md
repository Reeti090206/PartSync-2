# PartSync — Technical Attribute Extraction & Unit Normalization

**Module:** `backend/app/modules/normalization/attributes.py`  
**Scope:** Checkpoint 4.5 — Deterministic, rule-based attribute extraction and engineering unit normalization reusable by compatibility classification (Checkpoint 4.6) and future inventory import workflows.

---

## 1. Precedence & Safety Principles

`extract_technical_attributes(...)` builds an `ExtractedTechnicalSpecs` model using strict precedence:

1. **`STRUCTURED_SPECS` (`Part.specs` JSONB):** Verified structured attributes are normalized first and are **never overwritten** by text extraction. If unstructured text disagrees with a structured value, the discrepancy is recorded in `ambiguous_values`.
2. **`MODEL_FIELD` (`Part.manufacturer`, `Part.canonical_part_number`):** Preserved and normalized using `normalize_manufacturer()` and `normalize_part_number()`.
3. **`TEXT_EXTRACTED` (`name`, `description`, `canonical_part_number`):** Fills only missing attributes when reliably identifiable.

- Missing attributes remain `None` — no specifications are ever invented.
- Original values and original units (`original_value`, `original_unit`) are preserved alongside normalized base-unit values inside `attributes[field_name]`.
- Conflicting, range-based, or unitless measurements are recorded in `ambiguous_values` instead of guessing a single scalar.

---

## 2. Supported Attributes & Base Units

| Attribute | Base Unit | Supported Inputs / Conversions |
|---|---|---|
| `bore_mm`, `od_mm`, `length_mm`, `width_mm`, `height_mm`, `thickness_mm` | `mm` | `mm`, `cm` (`×10`), `m` (`×1000`), `in` / `inch` / `inches` / `"` (`×25.4`), including fractional inches (`1/2"` -> `12.7 mm`). Bearing triplets (`25x52x15` in bearing context or with `mm`) map to `(bore_mm, od_mm, width_mm)`. |
| `voltage_v` | `V` | `V`, `VAC`, `VDC`, `kV` (`×1000`), `mV` (`×0.001`). Voltage ranges (`110-240V`) are stored in `additional_specs["voltage_range_v"]` and flagged ambiguous for scalar `voltage_v`. |
| `power_w` | `W` | `W`, `kW` (`×1000`), `mW` (`×0.001`), `MW` (`×1,000,000`), `HP` (`×745.7`). Unit case is inspected before lowercasing so `mW` and `MW` remain distinct. |
| `current_a` | `A` | `A`, `amp`/`amps`, `mA` (`×0.001`), `kA` (`×1000`). |
| `frequency_hz` | `Hz` | `Hz`, `kHz` (`×1000`), `MHz` (`×1,000,000`). Dual ratings (`50/60Hz`) are stored in `additional_specs["frequencies_hz"]` and flagged ambiguous for scalar `frequency_hz`. |
| `thread_size`, `thread_pitch_mm`, `thread_spec` | `mm` (pitch) | Metric (`M12x1.5`, `M10 thread`) and Imperial/Pipe (`1/2 BSP`, `3/8-16 UNC`, `1/4 NPT`, `G1/2`). Nominal pipe thread designations like `1/2 inch BSP` are **not** misconverted to `12.7 mm` lengths. |
| `bearing_type` | — | `DEEP_GROOVE_BALL`, `ANGULAR_CONTACT_BALL`, `SELF_ALIGNING_BALL`, `THRUST_BALL`, `TAPERED_ROLLER`, `CYLINDRICAL_ROLLER`, `SPHERICAL_ROLLER`, `NEEDLE_ROLLER`, `PILLOW_BLOCK`. |
| `seal_type` | — | Suffix codes (`2RS`, `2RS1`, `2RSR`, `RS`, `ZZ`, `2Z`, `DDU`, `LLU`, `VV`, `OPEN`) and explicit descriptions (`double rubber sealed` -> `2RS`, `metal shielded` -> `ZZ`). |
| `material` | — | `STAINLESS_STEEL_316`, `STAINLESS_STEEL_304`, `STAINLESS_STEEL`, `CHROME_STEEL`, `CARBON_STEEL`, `CAST_IRON`, `BRASS`, `BRONZE`, `ALUMINUM`, `COPPER`, `VITON_FKM`, `NBR_NITRILE`, `PTFE`, `EPDM`, `NYLON`, `POLYURETHANE`, `CERAMIC`, `STEEL`. |
| `manufacturer`, `model_number` | — | `Part.manufacturer` / `Part.canonical_part_number`, labeled `Model:` / `P/N:` tokens, and known OEM keywords. |
| `additional_specs` | — | `voltage_type` (`AC`/`DC`), `ip_rating`, `poles`, `speed_rpm`, `pressure_bar`, `voltage_range_v`, `frequencies_hz`. |

---

## 3. Ambiguities & Known Limitations

- **Unitless Measurements:** Unlabeled 2D pairs like `"Plate 100x50"` (no unit and no bearing context) are logged in `ambiguous_values` with `length_mm=None` and `width_mm=None`.
- **Multiple Values for the Same Attribute:** Descriptions containing multiple distinct voltages (e.g., `"24V coil, 230V contact"`) or multiple thread sizes flag `ambiguous_values` instead of picking one arbitrarily.
- **Rule-Based Extraction Scope:** Uncommon abbreviations or custom OEM-specific suffix codes not listed in the controlled patterns remain unextracted (`None`) rather than guessed.
