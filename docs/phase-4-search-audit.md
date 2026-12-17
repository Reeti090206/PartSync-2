# PartSync — Phase 4 Search Architecture Audit & Implementation Plan

**Checkpoint:** 4.1 — Backend and Search Architecture Audit  
**Branch:** `phase-4` (branched from `main` at `25c0779`)  
**Status:** Audit complete; implementation begins in Checkpoint 4.2 after approval.

---

## 1. Existing Backend Structure & Reusable Components

The backend is a FastAPI modular monolith under `backend/app/`:

- **Core (`backend/app/core/`):**
  - `config.py`: `Settings` / `get_settings()` loading `.env` (`DATABASE_URL`, `JWT_SECRET_KEY`, `CORS_ORIGINS`, `DEBUG`).
  - `exceptions.py`: `AppException(status_code, code, message, details)` producing the standard `{"error": {"code", "message", "details"}}` envelope, plus `not_found(...)`.
  - `pagination.py`: `PaginationParams` and `PaginatedResponse[T]` (`items`, `total`, `page`, `page_size`).
  - `rbac.py`: `ensure_org_access(...)` and `ensure_owner_or_admin(...)` for strict JWT-derived organization isolation.
  - `security.py`: Argon2/bcrypt hashing and PyJWT HS256 token creation/decoding (`sub`, `org_id`, `role`, `iat`, `exp`).
- **Database (`backend/app/db/`):**
  - `base.py`: `Base`, `UUIDPrimaryKeyMixin` (UUID PKs), `TimestampMixin` (`created_at`, `updated_at`).
  - `enums.py`: `OrgType`, `VerificationStatus`, `UserRole`, `PartCondition`, `InventoryVerificationStatus`, `AliasSourceType`, etc.
  - `models.py`: Central registry importing all 12 ORM models for Alembic.
  - `session.py`: Sync SQLAlchemy `engine`, `SessionLocal`, `get_db`, `check_database_health()`.
- **Implemented Modules (`backend/app/modules/`):**
  - `auth`: `User` model, `get_current_user`, `get_optional_current_user`, `require_roles`, mounted on `/api/auth/*` and `/api/v1/auth/*`.
  - `organizations`: `Organization`, `VerificationLog`, `CallerContext`, public vs. private schemas (`OrganizationPublic`, `OrganizationDetail`), admin verification workflow.
  - `inventory`: `Inventory` model and organization-isolated manual CRUD + stock verification (`POST /api/v1/inventory/{id}/verify`).
- **Placeholder / Unimplemented Modules:**
  - `normalization` (`models.py` only: `Part`, `PartAlias` — no `rules.py`, `schemas.py`, `service.py`, or `router.py` yet).
  - `imports` (`models.py` only: `InventoryImport`).
  - `procurement` (`models.py` only: `PartRequest`, `SupplierOffer`, `Reservation`, `Transaction`, `Notification`).
  - `search` and `compatibility` directories do not exist yet.

---

## 2. Data Model Audit (`Part`, `PartAlias`, `Inventory`, `Organization`)

### 2.1 `parts` (`app.modules.normalization.models.Part`)
- **Identity & Text Fields:** `id` (`UUID`), `canonical_part_number` (`VARCHAR(120)`, unique), `name` (`VARCHAR(255)`), `category` (`VARCHAR(100)`), `manufacturer` (`VARCHAR(120)`, nullable), `description` (`TEXT`, nullable).
- **Specifications:** `specs` (`JSONB`, `NOT NULL`, default `{}`).
- **Full-Text Search Vector:** `search_vector` (`TSVECTOR`, persisted `Computed(...)`) indexing `canonical_part_number`, `name`, `category`, and `description`.
  - **Audit Gap:** `manufacturer` is **not** included in the generated `search_vector` expression, so Checkpoint 4.4 queries for manufacturer names must explicitly query `Part.manufacturer` (e.g., FTS `to_tsvector` / `pg_trgm` `similarity` / `ILIKE`) rather than relying solely on `search_vector`.
- **Canonical Separation:** `parts` has no `organization_id` column; canonical identity is strictly separated from organization inventory.

### 2.2 `part_aliases` (`app.modules.normalization.models.PartAlias`)
- **Fields:** `id` (`UUID`), `part_id` (`FK -> parts.id ON DELETE CASCADE`), `alias_part_number` (`VARCHAR(120)`, unique), `alias_description` (`TEXT`, nullable), `source_type` (`IMPORT | MANUAL | SYSTEM`), `created_at`.
- **Audit Note:** Because `alias_part_number` has a global `UNIQUE` constraint and neither `parts` nor `part_aliases` stores a separate `normalized_part_number` column, Phase 4 exact/alias matching must normalize query inputs cleanly without altering raw stored values and handle any formatting variants (spaces, hyphens, slashes, dots) safely without conflating distinct part numbers.

### 2.3 `inventory` (`app.modules.inventory.models.Inventory`) & `organizations`
- **Relevant Fields:** `organization_id`, `part_id`, `original_part_number` (`VARCHAR(120)`, nullable), `original_name` (`TEXT`), `condition` (`PartCondition`), `available_quantity`, `reserved_quantity`, `free_quantity` property (`max(0, available_quantity - reserved_quantity)`), `unit_price`, `currency`, `warehouse_location`, `verification_status` (`PENDING | VERIFIED | FLAGGED`), `last_verified_at`, `is_synthetic`.
- **Authorization & Visibility Rules:**
  - Network search endpoints must require authentication (`get_current_user`).
  - Only listings belonging to `Organization.verification_status == VERIFIED` and `Inventory.verification_status == VERIFIED` may be surfaced in cross-organization search results (caller's own `PENDING` or `FLAGGED` inventory must not leak as verified network stock).
  - Cross-organization results must return `OrganizationPublic`-level summary metadata only (never `address`, `contact_email`, or `contact_phone`).

---

## 3. Database Indexes & PostgreSQL Extensions Audit

Defined in `backend/alembic/versions/cb8dd98a6e3e_initial_schema.py`:
- **Extensions enabled in migration:** `pgcrypto`, `postgis`, `pg_trgm`.
- **Existing Indexes on `parts`:**
  - `canonical_part_number` unique B-Tree
  - `idx_parts_category` (B-Tree on `category`)
  - `idx_parts_search_vector` (GIN on `search_vector`)
  - `idx_parts_name_trgm` (GIN `gin_trgm_ops` on `name`)
  - `idx_parts_pn_trgm` (GIN `gin_trgm_ops` on `canonical_part_number`)
  - `idx_parts_specs` (GIN `jsonb_path_ops` on `specs`)
- **Existing Indexes on `part_aliases`:**
  - `alias_part_number` unique B-Tree
  - `idx_part_aliases_part_id` (B-Tree on `part_id`)
  - `idx_part_aliases_pn_trgm` (GIN `gin_trgm_ops` on `alias_part_number`)
  - `idx_part_aliases_desc_trgm` (GIN `gin_trgm_ops` on `alias_description`)
- **Existing Indexes on `inventory`:**
  - `uq_inventory_org_part_cond` (`organization_id, part_id, condition`)
  - `idx_inventory_part_id`, `idx_inventory_org_id`
  - `idx_inventory_available_stock` (partial B-Tree on `part_id` where `(available_quantity - reserved_quantity) > 0`)
- **Current Environment Observation:** On this freshly cloned workstation, `backend/.venv` is not yet created, PostgreSQL is not listening on `127.0.0.1:5432`, and `psql` is not on `PATH` (per `docs/phase-2-test-report.md`, local PostgreSQL 17 also lacked `postgis.control` during Phase 2). Existing Phase 2 API tests run against an in-memory SQLite fixture while Alembic tests validate offline PostgreSQL DDL generation.
- **Migration Decision:** Existing tables and GIN/trigram/JSONB indexes cover Phase 4 needs without breaking Phase 1–3 compatibility. No schema migration is planned unless an index on `parts.manufacturer` becomes necessary (which would be proposed explicitly before implementation).

---

## 4. API Conventions & Endpoint Alignment

- **Auth:** `Authorization: Bearer <jwt>` via `get_current_user` (`app/modules/auth/dependencies.py`).
- **Errors & Pagination:** `AppException` error envelope and `PaginatedResponse[T]`.
- **Router Prefixes:** `auth/router.py` mounts both `/api/auth/*` and `/api/v1/auth/*`, while `organizations` and `inventory` mount `/api/v1/*`. To satisfy Phase 4 requirements (`POST /api/search/parts`, `GET /api/search/suggestions`, `POST /api/search/compare`) while keeping `/api/v1/*` parity for the Next.js `NEXT_PUBLIC_API_BASE_URL` convention, Checkpoint 4.8 will mount `/api/search/*` and `/api/v1/search/*` aliases cleanly.

---

## 5. Implementation Plan (Checkpoints 4.2 – 4.9)

1. **Checkpoint 4.2 (`normalization/rules.py`):** Implement deterministic part-number & query normalizers (case folding, whitespace collapse, separator normalization without collapsing distinct alphanumeric tokens, manufacturer prefix handling, safe handling of empty/invalid inputs) + unit tests.
2. **Checkpoint 4.3 (Exact Matching):** Implement exact matching across `Part.canonical_part_number`, `PartAlias.alias_part_number`, `Inventory.original_part_number`, and manufacturer-qualified identifiers with verified-org/inventory filtering and unit/API tests.
3. **Checkpoint 4.4 (Fuzzy & Full-Text Search):** Implement configurable PostgreSQL FTS (`search_vector` + `plainto_tsquery`/`websearch_to_tsquery` + `manufacturer`) and `pg_trgm` (`similarity` / `%`) search across parts, descriptions, manufacturers, and aliases with pagination and clean fallback behavior in SQLite test environments.
4. **Checkpoint 4.5 (Technical Attribute Extraction & Normalization):** Implement deterministic attribute parsing and unit normalization (`mm`/`cm`/`in`, `V`/`kV`, `W`/`kW`, material, thread type, bearing type, seal type, manufacturer, model number) preserving original spec values and safely handling missing fields without inventing specs.
5. **Checkpoint 4.6 (Compatibility Classification):** Implement `compatibility` module classifying every candidate into `EXACT_MATCH`, `POTENTIAL_ALTERNATIVE`, `RELATED_PART`, or `INCOMPATIBLE`, identifying matching/conflicting/missing attributes, requiring engineering validation on alternatives, and producing human-readable explanations.
6. **Checkpoint 4.7 (Explainable Search Ranking):** Implement configurable scoring combining exact/alias/text/manufacturer/spec/compatibility/availability/freshness signals (explicitly excluding distance, price, and delivery for Phase 5+), keeping relevance separate from interchangeability and returning a per-factor breakdown.
7. **Checkpoint 4.8 (Search API Endpoints):** Implement `POST /api/search/parts`, `GET /api/search/suggestions`, and `POST /api/search/compare` (plus `/api/v1/search/*` aliases) with strict Pydantic v2 validation, pagination, auth, and `OrganizationPublic` isolation.
8. **Checkpoint 4.9 (Testing & Documentation):** Expand end-to-end search test coverage, run full backend regression suite, and update search architecture/API/setup documentation.
