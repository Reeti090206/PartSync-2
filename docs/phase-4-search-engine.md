# PartSync — Phase 4 Search Engine & Matching Intelligence

**Scope:** Checkpoints 4.1 – 4.9 (Complete Phase 4 implementation on branch `phase-4`).  
**Detailed Module References:**
- [Normalization Rules](normalization-rules.md)
- [Technical Attribute Extraction & Unit Normalization](technical-attributes.md)
- [Technical Compatibility Classification](compatibility-classification.md)
- [Explainable Search Ranking](search-ranking.md)
- [Search API Endpoint Reference](search-api.md)

---

## 1. Search Architecture Overview

The Phase 4 search engine is structured cleanly as modular layers under `backend/app/modules/`:

```
app/modules/normalization/
  ├── models.py        # Part, PartAlias (canonical identity separate from Inventory)
  ├── rules.py         # Deterministic PN, alias, manufacturer, and query normalizers
  └── attributes.py    # Deterministic technical attribute extraction & SI unit conversion

app/modules/compatibility/
  ├── schemas.py       # Classification tiers, conflicts, missing specs, tolerances
  └── service.py       # Spec comparison & EXACT / POTENTIAL_ALTERNATIVE / RELATED / INCOMPATIBLE rules

app/modules/search/
  ├── repository.py    # Parameterized PostgreSQL FTS / pg_trgm queries & batched inventory fetch
  ├── schemas.py       # Exact, Hybrid Search, Ranking Breakdown, Separated Dimensions, API payloads
  ├── ranking.py       # Configurable multi-signal ranking, non-probability guards, tie-breaking
  ├── service.py       # Authoritative tier pipeline + API target resolution
  └── router.py        # Authenticated REST routes (/api/search/* and /api/v1/search/*)
```

---

## 2. Normalization Rules

Implemented in `app/modules/normalization/rules.py`:
- Uppercase ASCII folding for part identifiers; whitespace collapsing and consistent separator normalization (`-`).
- Preserves meaningful alphanumeric distinctions and decimals (`M12x1.5` vs `M12x1.75`, `6205-2RS` vs `6205-2RS1`, `6205-2RS` vs `6205-ZZ`).
- Explicit manufacturer normalization (`normalize_manufacturer`) and safe prefix handling (`strip_manufacturer_prefix` — only stripped when explicitly identified).
- Original `Part.canonical_part_number`, `PartAlias.alias_part_number`, and `Part.specs` values are never mutated during search.

---

## 3. Matching Priority & Retrieval Pipeline

`search_parts(...)` executes stages in strict priority and deduplicates by canonical `Part.id`:

1. **`CANONICAL_PART_NUMBER`** — Exact normalized match against `Part.canonical_part_number`.
2. **`REGISTERED_ALIAS`** — Exact normalized match against `PartAlias.alias_part_number`.
3. **`MANUFACTURER_QUALIFIED`** — Explicit normalized manufacturer prefix resolution.
4. **`FULL_TEXT`** — PostgreSQL `plainto_tsquery('english', ...)` across `Part.search_vector`, `to_tsvector('english', coalesce(Part.manufacturer, ''))`, and aggregated `PartAlias` text.
5. **`FUZZY`** — PostgreSQL `pg_trgm` `%` (`similarity_threshold = 0.25`) and `<%` (`word_similarity_threshold = 0.45`) across `Part.name`, `Part.canonical_part_number`, `Part.description`, `Part.manufacturer`, and `PartAlias`.

---

## 4. Technical Attribute Extraction & Compatibility

- **Attribute Extraction (`attributes.py`):** Extracts dimensions (`mm`, `cm`, `m`, `inch` → `mm`), voltage (`V`, `kV`, `mV`), AC/DC type, power (`W`, `kW`, `MW`, `mW`, `HP` → `W`), current (`A`, `mA`, `kA`), frequency (`Hz`, `kHz`, `MHz`), metric/imperial thread specs (`size`, `pitch_mm`, series), materials, bearing types, and seal codes. Verified `Part.specs` (`STRUCTURED_SPECS`) always take precedence and are never overwritten. Ambiguities (`110-240VAC`, `50/60Hz`, unitless `100x50`) are logged without guessing.
- **Compatibility Classification (`compatibility/service.py`):**
  - `EXACT`: Confirmed canonical identity or `>= 3` verified matching attributes with zero conflicts, zero blocking missing specs, and zero ambiguities (`requires_engineering_validation = False`).
  - `POTENTIAL_ALTERNATIVE`: Zero `CRITICAL` conflicts and `>= 2` technical matches (at least 1 core fit/electrical/thread match), disclosing `WARNING` differences (e.g., `seal_type` `2RS` vs `ZZ`, `material`, `ip_rating`) and requiring engineering sign-off (`requires_engineering_validation = True`).
  - `RELATED`: Zero `CRITICAL` conflicts, insufficient technical evidence to confirm interchangeability (`requires_engineering_validation = True`).
  - `INCOMPATIBLE`: One or more confirmed `CRITICAL` conflicts (bore/OD/width, voltage/AC-DC, frequency, poles, thread size/pitch/standard, bearing type, incompatible units). Cannot be masked by high textual similarity.

---

## 5. Explainable Ranking & Separated Dimensions

- **Default Weights (`RankingConfig`):** `exact_match_weight = 0.35`, `full_text_weight = 0.20`, `fuzzy_similarity_weight = 0.14`, `technical_attribute_weight = 0.15`, `compatibility_weight = 0.12`, `manufacturer_match_weight = 0.06`, `inventory_availability_weight = 0.07`, `inventory_freshness_weight = 0.05`, `incompatible_penalty = 0.40`.
- **Non-Probability Guarantee:** Every `SearchRankingBreakdown` sets `is_probability = False` and explains exact signal contributions, positive/negative signals, and missing specs.
- **Separated Dimensions (`SeparatedSearchDimensions`):** Keeps `search_relevance`, `technical_compatibility`, `stock_availability`, `distance_km` (`None` until Phase 5 PostGIS), `unit_price` (`None` unless stocked listings share a single price), and `delivery_estimate` (`None`) distinct.
- **Performance:** All SQL queries bound candidate size (`max_fts_candidates = 200`, `max_fuzzy_candidates = 200`), use `selectinload(Part.aliases)`, and load visible inventory via a single batched `IN` query (`fetch_visible_inventory_for_parts`).

---

## 6. REST Endpoints, Auth & Visibility

All routes in `app/modules/search/router.py` mount on both `/api/search/*` and `/api/v1/search/*` and require `Authorization: Bearer <jwt>` (`get_current_user`):
- `POST /api/v1/search/parts` (`PartSearchRequest` -> `PartSearchResponse`)
- `GET /api/v1/search/parts` (`PartSearchResponse`)
- `GET /api/v1/search/exact` (`ExactPartSearchResult`)
- `POST /api/v1/search/compare` (`PartCompareRequest` -> `PartCompareResponse`)

Client-supplied `organization_id` fields are rejected (`extra="forbid"`, `422`), organization isolation uses JWT claims strictly, and cross-organization stock strictly filters on `Organization.verification_status == VERIFIED` and `Inventory.verification_status == VERIFIED`, returning `OrganizationPublic` metadata only.

Example request (`POST /api/v1/search/parts`):
```json
{
  "query": "ball bearing",
  "category": "Bearings",
  "target_specs": {
    "bore_mm": 25,
    "od_mm": 52,
    "width_mm": 15,
    "bearing_type": "DEEP_GROOVE_BALL",
    "seal_type": "2RS"
  },
  "exclude_incompatible": false,
  "page": 1,
  "page_size": 20
}
```

---

## 7. PostgreSQL Extensions, Migrations & Validation (Windows PowerShell)

Alembic migration chain (`<base> -> cb8dd98a6e3e -> ecdd94ac3f8c (head)`) requires extensions `pgcrypto`, `postgis`, and `pg_trgm` plus GIN indexes (`idx_parts_search_vector`, `idx_parts_name_trgm`, `idx_parts_pn_trgm`, `idx_parts_manufacturer_trgm`, `idx_parts_description_trgm`, `idx_parts_manufacturer_fts`, `idx_part_aliases_pn_trgm`, `idx_part_aliases_desc_trgm`).

```powershell
cd backend

# 1. Verify Alembic migrations & offline PostgreSQL DDL (no live DB required)
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic upgrade head --sql
.\.venv\Scripts\python.exe -m pytest -v tests/test_migrations.py

# 2. Run full SQLite unit, search, compatibility, ranking, and API test suite
$env:DATABASE_URL="sqlite://"
.\.venv\Scripts\python.exe -m pytest -v tests/test_models.py tests/test_organizations.py tests/test_security_rbac.py tests/test_inventory.py tests/test_auth.py tests/test_normalization_rules.py tests/test_exact_search.py tests/test_fuzzy_fts_search.py tests/test_technical_attributes.py tests/test_compatibility_classification.py tests/test_explainable_ranking.py tests/test_search_api.py tests/test_search_e2e.py

# 3. Live PostgreSQL validation (when PostgreSQL 15+ with pg_trgm and postgis is running)
$env:DATABASE_URL="postgresql+psycopg://postgres:<password>@localhost:5432/partsync_dev"
.\.venv\Scripts\python.exe -m alembic upgrade head
$env:PARTSYNC_TEST_PG_URL=$env:DATABASE_URL
.\.venv\Scripts\python.exe -m pytest -v tests/test_fuzzy_fts_search.py -k live_postgresql
```

---

## 8. Known Limitations

- **Live PostgreSQL Validation Pending:** On this workstation, PostgreSQL is not running on `127.0.0.1:5432`, so live PostgreSQL FTS/`pg_trgm` queries, `EXPLAIN ANALYZE` index-usage verification, and live `alembic upgrade`/`downgrade` execution remain unverified until connected to a live PostgreSQL instance (`test_live_postgresql_fts_and_pg_trgm_integration` is skipped cleanly when `PARTSYNC_TEST_PG_URL` is unset).
- **Autocomplete (`GET /api/search/suggestions`) & Geospatial (`distance_km`) Deferred:** Deferred to later scope/Phase 5 PostGIS integration.
- **Engineering Sign-Off Required:** Attribute extraction and compatibility rules are deterministic engineering aids; `POTENTIAL_ALTERNATIVE` and `RELATED` results always require qualified engineering review.
