# PartSync — Part Number & Query Normalization Rules

**Module:** `backend/app/modules/normalization/rules.py`  
**Scope:** Checkpoint 4.2 — Deterministic, framework-independent normalization utilities reusable by Phase 4 search and future Excel/CSV import modules.

---

## 1. Design Principles

1. **Original Values Preserved:** Normalization never overwrites `Part.canonical_part_number`, `PartAlias.alias_part_number`, or `Inventory.original_part_number` in the database.
2. **Deterministic & Idempotent:** Calling `normalize_part_number(normalize_part_number(x))` yields the exact same output as `normalize_part_number(x)`.
3. **No Unsafe Equivalences:** Separator boundaries between tokens are preserved as `-` so structurally different identifiers (e.g., `12-34` vs. `123-4`, `6205-2RS` vs. `6205-2RS1`, `6205-2RS` vs. `62052RS`, `M12x1.5` vs. `M12x1.75`) are never collapsed into the same normalized string.
4. **Safe Invalid Input Handling:** Non-string values (`None`, numbers, lists, dicts, booleans), empty/whitespace-only strings, and punctuation-only strings safely return `None` (or `[]` for `tokenize_search_query`) without raising exceptions.

---

## 2. Part Number Normalization (`normalize_part_number`)

### Rules
1. Reject non-`str` inputs (`None`, `int`, `float`, `bool`, containers) by returning `None`.
2. Apply Unicode `NFKC` normalization, strip zero-width characters (`\u200b`, `\ufeff`), map Unicode dash variants (`–`, `—`, `−`, `－`) to ASCII `-`, and normalize whitespace.
3. Convert all alphabetic characters to **uppercase**.
4. Preserve decimal dots flanked by digits (`(?<=\d)\.(?=\d)`), such as `M12x1.5` or `25.4`.
5. Normalize common separators (spaces, `-`, `_`, `/`, `\`, non-decimal `.`, delimiter punctuation) into a single `-` between alphanumeric tokens, and strip leading/trailing `-`.
6. Return `None` if no alphanumeric character remains.

### Examples (Part Numbers & Aliases)

| Raw Input | `normalize_part_number` | Notes |
|---|---|---|
| `" 6205 - 2rs "` | `"6205-2RS"` | Trimmed, uppercased, spaces around `-` collapsed |
| `"6205_2rs"` | `"6205-2RS"` | Underscore normalized to `-` |
| `"6205/2rs"` | `"6205-2RS"` | Slash normalized to `-` |
| `"6205   2RS"` | `"6205-2RS"` | Repeated spaces normalized to `-` |
| `"６２０５－２ｒｓ"` | `"6205-2RS"` | Fullwidth Unicode normalized via NFKC |
| `"SKF 6205 2RS1"` | `"SKF-6205-2RS1"` | Manufacturer prefix preserved unless explicitly stripped |
| `"M12x1.5"` | `"M12X1.5"` | Decimal point between digits preserved |
| `"6205.2RS"` | `"6205.2RS"` | Digit-flanked `.` preserved (distinct from `6205-2RS`) |
| `"SKF.6205"` | `"SKF-6205"` | Non-digit-flanked `.` separator normalized to `-` |
| `"---"` / `""` / `None` / `123` | `None` | Empty/invalid inputs handled safely |

### Identifiers That Must Remain Distinct
- `6205-2RS` vs. `6205-ZZ` (different seal type)
- `6205-2RS` vs. `6205-2RS1` (different OEM suffix)
- `12-34` vs. `123-4` (different token boundaries)
- `6205-2RS` vs. `62052RS` (separator-preserving canonical key vs. unseparated string)
- `M12x1.5` vs. `M12x1.75` (different thread pitch)
- `ABB-100` vs. `SKF-100` (different OEM prefix)

---

## 3. Search Query Normalization (`normalize_search_query`)

Unlike part-number normalization, `normalize_search_query` avoids forcing hyphens between natural-language words:
1. Applies Unicode `NFKC`, dash normalization, whitespace collapse, and **lowercase** conversion.
2. Preserves decimal points (`25.4mm`, `5.5kw`) and intra-token `-` or `/` (`6205-2rs`, `3-phase`, `1/2`).
3. Replaces surrounding punctuation (`,`, `;`, `:`, `(`, `)`, `!`, `?`, quotes) with spaces while keeping word boundaries intact.

| Raw Search Query | `normalize_search_query` | `tokenize_search_query` |
|---|---|---|
| `"  Deep   Groove  Ball Bearing, 25x52x15 mm! "` | `"deep groove ball bearing 25x52x15 mm"` | `["deep", "groove", "ball", "bearing", "25x52x15", "mm"]` |
| `"SKF 6205-2RS1 (Rubber Seal); 25.4mm"` | `"skf 6205-2rs1 rubber seal 25.4mm"` | `["skf", "6205-2rs1", "rubber", "seal", "25.4mm"]` |
| `"1/2 inch BSP brass valve — 24V"` | `"1/2 inch bsp brass valve 24v"` | `["1/2", "inch", "bsp", "brass", "valve", "24v"]` |

---

## 4. Manufacturer, Alias, and Lookup Helpers

- `normalize_manufacturer(value)`: Uppercases and collapses spaces in OEM names (`"Schneider  Electric"` -> `"SCHNEIDER ELECTRIC"`).
- `normalize_alias_part_number(value)`: Alias wrapper around `normalize_part_number` keeping original `PartAlias.alias_part_number` unmodified.
- `strip_manufacturer_prefix(part_number, manufacturer)`: Strips a leading `<MANUFACTURER>-` prefix **only** when `manufacturer` is explicitly known and matches the leading token (`("SKF 6205-2RS1", "SKF")` -> `"6205-2RS1"`).
- `build_part_number_compact_key(value)`: Strips separators (`"6205-2RS"` -> `"62052RS"`) **only** for candidate lookup generation, never as proof of part equivalence.
- `normalize_part_identifier(value, manufacturer=None)`: Returns a `NormalizedPartIdentifier` dataclass containing `original`, `normalized`, `without_manufacturer`, and `compact_key`.

---

## 5. Reuse Guidelines

- **Search Engine (Checkpoints 4.3–4.8):** Use `normalize_part_number` + `strip_manufacturer_prefix` for exact/alias matching, `normalize_search_query` / `tokenize_search_query` for FTS and `pg_trgm` queries, and `normalize_manufacturer` for manufacturer matching.
- **Inventory Import (Future Phase):** Explicitly convert numeric Excel/CSV cells to `str` before passing to `normalize_part_identifier`, store raw strings in `Inventory.original_part_number` and `PartAlias.alias_part_number`, and use `normalized` for canonical lookup.
