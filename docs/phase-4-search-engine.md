# PartSync — Hybrid Search Engine (Checkpoints 4.2 – 4.4)

This document describes the PartSync backend search pipeline implemented under `backend/app/modules/normalization/` and `backend/app/modules/search/`.

---

## 1. Search Priority Order

`search_parts(...)` executes stages in strict descending priority and deduplicates results by canonical `Part.id` so a fuzzy or full-text result never overrides or duplicates an exact match:

1. **`CANONICAL_PART_NUMBER`** — Exact normalized match against `Part.canonical_part_number`.
2. **`REGISTERED_ALIAS`** — Exact normalized match against `PartAlias.alias_part_number` resolved to its canonical `Part`.
3. **`MANUFACTURER_QUALIFIED`** — Explicit `strip_manufacturer_prefix()` match against `Part.manufacturer` (never guesses prefixes).
4. **`FULL_TEXT`** — PostgreSQL Full-Text Search across `Part.search_vector` (`canonical_part_number`, `name`, `category`, `description`), `Part.manufacturer`, and `PartAlias` (`alias_part_number`, `alias_description`).
5. **`FUZZY`** — PostgreSQL `pg_trgm` approximate matching across `Part.name`, `Part.canonical_part_number`, `Part.description`, `Part.manufacturer`, and `PartAlias`.

---

## 2. Full-Text Search Behavior

- **PostgreSQL Native Path (`fetch_full_text_candidates_pg`):**
  - Uses parameterized `plainto_tsquery('english', norm_query)` to avoid syntax errors on hyphenated part numbers (`6205-2rs`) or dimension strings (`25x52x15`).
  - Queries `Part.search_vector @@ ts_query` (`idx_parts_search_vector`) **plus** `to_tsvector('english', coalesce(Part.manufacturer, '')) @@ ts_query` (`idx_parts_manufacturer_fts`) because `Part.search_vector` does not include `manufacturer`.
  - Also searches `PartAlias` (`alias_part_number` and `alias_description`) aggregated per `part_id` to prevent duplicate `Part` rows.
  - Ranks candidates using `ts_rank_cd` and applies SQL `LIMIT` (`SearchConfig.max_fts_candidates`, default `200`).
- **SQLite Test Fallback (`fetch_full_text_candidates_sqlite`):**
  - Used only when `dialect != "postgresql"` so unit/API tests can run in in-memory SQLite without PostgreSQL. Does **not** validate PostgreSQL `tsvector` or GIN index behavior.

---

## 3. Fuzzy Matching Behavior & Similarity Thresholds

- **PostgreSQL Native Path (`fetch_fuzzy_candidates_pg`):**
  - Configures transaction-local thresholds safely via `set_config('pg_trgm.similarity_threshold', ..., true)` and `set_config('pg_trgm.word_similarity_threshold', ..., true)`.
  - Uses `%` (`similarity`) and `<%` (`word_similarity`) operators directly on indexed columns (`Part.name`, `Part.canonical_part_number`, `Part.description`, `Part.manufacturer`, `PartAlias.alias_part_number`, `PartAlias.alias_description`) so GIN `gin_trgm_ops` indexes are utilized.
  - Bounded by SQL `LIMIT` (`SearchConfig.max_fuzzy_candidates`, default `200`).
- **Default Configurable Thresholds (`SearchConfig`):**
  - `trigram_threshold`: `0.25` (full-string similarity for typos like `6205-2RZ` or `Schneidr`)
  - `word_similarity_threshold`: `0.45` (substring word-window matching for incomplete misspelled descriptions like `bal beering`)
  - `min_fuzzy_score`: `0.25` (minimum winning field similarity required to keep a fuzzy candidate)

---

## 4. Required PostgreSQL Extensions & Indexes

Migrations `cb8dd98a6e3e` and `ecdd94ac3f8c` require:
- Extensions: `pgcrypto`, `postgis`, `pg_trgm`
- `parts` indexes:
  - `idx_parts_search_vector` (`GIN (search_vector)`)
  - `idx_parts_name_trgm` (`GIN (name gin_trgm_ops)`)
  - `idx_parts_pn_trgm` (`GIN (canonical_part_number gin_trgm_ops)`)
  - `idx_parts_manufacturer_trgm` (`GIN (manufacturer gin_trgm_ops)`) — added in `ecdd94ac3f8c`
  - `idx_parts_description_trgm` (`GIN (description gin_trgm_ops)`) — added in `ecdd94ac3f8c`
  - `idx_parts_manufacturer_fts` (`GIN (to_tsvector('english', coalesce(manufacturer, '')))`) — added in `ecdd94ac3f8c`
- `part_aliases` indexes:
  - `idx_part_aliases_pn_trgm` (`GIN (alias_part_number gin_trgm_ops)`)
  - `idx_part_aliases_desc_trgm` (`GIN (alias_description gin_trgm_ops)`)

---

## 5. Running Tests (Windows PowerShell)

```powershell
cd backend

# Offline SQLite unit + search + migration + model tests
.\.venv\Scripts\python.exe -m pytest -v tests/test_fuzzy_fts_search.py tests/test_exact_search.py tests/test_normalization_rules.py tests/test_models.py tests/test_migrations.py

# Full SQLite API regression suite
$env:DATABASE_URL="sqlite://"
.\.venv\Scripts\python.exe -m pytest -v tests/test_models.py tests/test_organizations.py tests/test_security_rbac.py tests/test_inventory.py tests/test_auth.py tests/test_normalization_rules.py tests/test_exact_search.py tests/test_fuzzy_fts_search.py

# Optional live PostgreSQL FTS + pg_trgm integration check (requires PostgreSQL + alembic upgrade head)
$env:PARTSYNC_TEST_PG_URL="postgresql+psycopg://postgres:<password>@localhost:5432/partsync_dev"
.\.venv\Scripts\python.exe -m pytest -v tests/test_fuzzy_fts_search.py -k live_postgresql
```

---

## 6. Known Limitations

- PostgreSQL FTS (`tsvector`) and `pg_trgm` SQL compilation is tested against SQLAlchemy's PostgreSQL dialect, while behavioral tests run on the SQLite fallback when a local PostgreSQL instance is unavailable (`PARTSYNC_TEST_PG_URL` unset). Live PostgreSQL validation requires running `alembic upgrade head` against PostgreSQL 15+ with `pg_trgm` and `postgis` installed.
- Relevance scoring in Checkpoint 4.4 orders candidates within FTS/fuzzy tiers only; multi-signal explainable ranking (availability, freshness, compatibility tie-breakers) is deferred to Checkpoint 4.7.
