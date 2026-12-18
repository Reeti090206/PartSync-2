# PartSync — Phase 5 Inventory Import & Supplier Stock Onboarding Guide

**Scope:** Checkpoints 5.1 – 5.11 on branch `phase-5` (stacked on open PR #4 `phase-4`).  
**Related Docs:** [Phase 5 Architecture Audit](phase-5-import-architecture.md) &bull; [Phase 4 Search Engine](phase-4-search-engine.md)

---

## 1. System Architecture & Lifecycle

The Phase 5 onboarding workflow stages supplier spreadsheets safely before committing updates to live `inventory`:

```
app/modules/imports/
  ├── models.py      # InventoryImport extensions + InventoryImportRow staging table
  ├── parser.py      # Secure CSV & XLSX parser (content check, encoding fallback, size/row limits)
  ├── mapper.py      # Supplier column auto-detection, manual remapping, Phase 4 normalizers
  ├── validator.py   # Row-level validation & duplicate detection (VALID/WARNING/INVALID/DUPLICATE/MANUAL_REVIEW)
  ├── matcher.py     # Phase 4 canonical/alias/mfg matching + fuzzy candidate suggestions + safe Part creation
  ├── schemas.py     # Pydantic v2 request, preview, review, and job summary contracts
  ├── service.py     # Transactional, org-isolated preview/review/approval/execution orchestrator
  └── router.py      # Authenticated FastAPI endpoints under /api/v1/imports/* and /api/imports/*
```

**Workflow States (`ImportWorkflowStatus`):**
`UPLOADED` → (`MAPPED`) → `PREVIEW_READY` → `APPROVED` → `EXECUTING` → `COMPLETED` | `COMPLETED_WITH_ERRORS` | `FAILED` | `CANCELLED`.

---

## 2. Database & Migration Changes (`404046e16057`)

Alembic revision `404046e16057_add_import_staging_tables.py` (parent `ecdd94ac3f8c`):
1. **Extends `inventory_imports`** non-destructively with file metadata (`file_size_bytes`, `file_sha256`), `workflow_status`, `quantity_mode` (`REPLACE | INCREMENT`), `detected_headers`, `column_mapping`, `mapping_confidence`, extended row counters (`valid_rows`, `warning_rows`, `duplicate_rows`, `manual_review_rows`, `skipped_rows`), approval/execution audit (`approved_by`, `approved_at`, `executed_by`, `execution_idempotency_key`), `is_synthetic`, non-negative check constraints, and `idx_imports_org_workflow`.
2. **Creates `inventory_import_rows`** storing `raw_data` JSONB alongside normalized fields, `extracted_specs`, `normalization_provenance`, `validation_status`, `errors`/`warnings`, `match_status`, `matched_part_id`, `match_candidates`, `action` (`PENDING | INSERT | UPDATE | SKIP | ERROR`), and `execution_status` (`PENDING | APPLIED | SKIPPED | FAILED`), indexed by `(import_id, validation_status)`, `(organization_id, import_id)`, `matched_part_id`, and `(import_id, normalized_part_number)` with unique `(import_id, row_number)`.

---

## 3. Supported File Formats & Parsing Protections

- **Formats:** `.csv` (UTF-8 BOM, UTF-8, UTF-16, Windows-1252, Latin-1; `,`, `;`, `\t`, `|` delimiter sniffing) and `.xlsx` (OpenPyXL `read_only=True, data_only=True`).
- **Safety Guards:**
  - Rejects unsupported extensions (`400 UNSUPPORTED_FILE_TYPE`), binary ZIPs disguised as `.csv`, non-ZIP files disguised as `.xlsx`, empty files (`400 EMPTY_FILE`), missing/blank headers (`400 MISSING_HEADERS`), and duplicate headers (`400 DUPLICATE_HEADERS`).
  - Preserves raw string values (including leading zeros such as `"006205-2RS"`).
  - Enforces bounded streaming upload read (`10 MB` max, `413 FILE_TOO_LARGE`), `5,000` data rows (`413 ROW_LIMIT_EXCEEDED`), `100` active columns, and `50 MB` uncompressed XLSX zip-bomb protection.
  - Sanitizes client filenames and never executes spreadsheet formulas or writes untrusted filenames directly to disk.

---

## 4. Column Mapping, Normalization & Validation

- **Recognized Fields:** `part_number`* (`PN`/`SKU`/`OEM No`), `name`* (`Product Name`/`Item Description`), `quantity`* (`Qty`/`Stock`/`On Hand`), `manufacturer` (`Brand`/`Make`/`OEM`), `category`, `description`, `unit` (`UOM`), `unit_price` (`Rate`/`Price`), `currency`, `condition`, `warehouse_location` (`Bin`/`Rack`). (`*` required).
- **Normalization (`mapper.py`):** Reuses Phase 4 `normalize_part_number`, `normalize_search_query`, `normalize_manufacturer`, and `extract_technical_attributes`. Converts discrete count units (`pcs`, `units`, `set`, `pair`, `dozen` → `PCS` × 12) while refusing to truncate fractional integers (`"5.5"`) or guess weight/length counts (`"5 kg"` → flagged `INVALID` `UNSUPPORTED_UNIT`). Parses currency prefixes (`₹`, `$`, `€`, `£`) and condition aliases (`Surplus` → `SURPLUS_UNUSED`).
- **Validation (`validator.py`):** Classifies each row independently as `VALID`, `WARNING`, `INVALID`, `DUPLICATE`, or `MANUAL_REVIEW`. Duplicate normalized part+condition rows and duplicate resolved `(part_id, condition)` cross-references within a file are isolated cleanly without invalidating earlier valid rows.

---

## 5. Canonical Part Matching & Safe Execution

- **Matching (`matcher.py`):** Authoritatively links only exact canonical (`EXACT_CANONICAL`), registered alias (`EXACT_ALIAS`), or explicit manufacturer-qualified matches (`EXACT_MANUFACTURER`). Ambiguous exact hits and FTS/fuzzy suggestions are surfaced solely as `match_candidates` requiring `MANUAL_REVIEW` — **never auto-linked**. Unmatched rows require explicit `SKIP`, manual part selection, or `create_new_part=True` approval (`create_canonical_part_safely` re-checks canonical & alias uniqueness prior to insert).
- **Execution (`service.py`):**
  - Requires `workflow_status == APPROVED` and owning `Organization.verification_status == VERIFIED` (`403 ORG_NOT_VERIFIED`).
  - Protects `Inventory.reserved_quantity`: updates fail safely inside per-row nested savepoints (`BELOW_RESERVED_QUANTITY`) if projected `available_quantity < reserved_quantity`.
  - Enforces row locking (`with_for_update()` on PostgreSQL) and idempotency keys (`execution_idempotency_key`) so repeated execution returns the completed job without double-counting stock.

---

## 6. REST Endpoints (`/api/v1/imports/*` & `/api/imports/*`)

All routes require `Authorization: Bearer <jwt>` (`get_current_user`) and enforce `ensure_org_access(current_user, job.organization_id, allow_network_admin=False)`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/imports/template` | Download sample CSV inventory template |
| `POST` | `/api/v1/imports/upload` | Upload CSV/XLSX (`multipart/form-data`), auto-map, and stage preview |
| `GET` | `/api/v1/imports` | Paginated organization import history |
| `GET` | `/api/v1/imports/{import_id}` | Job metadata, counters, and error summary |
| `PUT` | `/api/v1/imports/{import_id}/mapping` | Apply manual column mapping & re-validate |
| `GET` | `/api/v1/imports/{import_id}/preview` | Filterable/paginated staging preview + expected diff counts |
| `PATCH` | `/api/v1/imports/{import_id}/rows/{row_id}` | Review row (link candidate `part_id`, approve new part, edit qty/price, or `SKIP`) |
| `POST` | `/api/v1/imports/{import_id}/approve` | Approve reviewed preview prior to commit |
| `POST` | `/api/v1/imports/{import_id}/execute` | Execute approved import transactionally (supports `idempotency_key`) |
| `POST` | `/api/v1/imports/{import_id}/cancel` | Cancel an unexecuted staged job |

---

## 7. Frontend Workflow (`/inventory/import`)

- Enabled in sidebar navigation (`Import Stock` for `FACTORY`, `SUPPLIER`, `REPAIR_SHOP`) and dashboard quick action.
- Components under `frontend/src/components/imports/`:
  1. `ImportUploadCard`: Drag-and-drop CSV/XLSX uploader, quantity mode selector, sample template download.
  2. `ColumnMappingPanel`: Header confidence indicators, required/duplicate warnings, manual remapping.
  3. `ImportPreviewWorkspace` + `RowReviewDialog`: Expected insert/update/review summary KPIs, status filters, pagination, candidate match chooser, new-part approval, row edit/skip, confirmation dialog, and live execution summary.
  4. `ImportHistoryPanel`: Organization import history table with status badges and job inspection.

---

## 8. Running Tests & Validation (Windows PowerShell)

```powershell
# Backend Alembic & Unit/API/E2E tests (SQLite)
cd backend
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m alembic upgrade head --sql
.\.venv\Scripts\python.exe -m pytest -v tests/test_migrations.py
$env:DATABASE_URL="sqlite://"
.\.venv\Scripts\python.exe -m pytest -v tests/ --ignore=tests/test_migrations.py --ignore=tests/test_health.py

# Live PostgreSQL verification (when PostgreSQL 15+ is running locally)
$env:DATABASE_URL="postgresql+psycopg://postgres:<password>@localhost:5432/partsync_dev"
.\.venv\Scripts\python.exe -m alembic upgrade head

# Frontend validation
cd ..\frontend
npm.cmd run lint
npm.cmd run build
```

---

## 9. Known Limitations

- Local PostgreSQL was not running during Phase 5 validation, so live PostgreSQL migration execution (`upgrade`/`downgrade`) and `SELECT ... FOR UPDATE` row-locking under PostgreSQL concurrency remain unverified against a live PostgreSQL instance (validated cleanly via SQLite test suites and offline PostgreSQL DDL generation).
- Browser interactive Playwright/Cypress automation was not configured in `frontend/package.json`; frontend was verified via `next lint`, TypeScript validation, and `next build` production bundle compilation.
