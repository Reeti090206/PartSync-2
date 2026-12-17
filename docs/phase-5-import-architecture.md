# PartSync — Phase 5 Inventory Import & Supplier Stock Onboarding Architecture

**Checkpoint:** 5.1 — Inventory Import Architecture and Audit  
**Branch:** `phase-5` (stacked on open PR #4 `phase-4` at `85fa0ad`)  

---

## 1. Existing System Audit

### 1.1 Existing Database Models
- **`inventory_imports` (`app.modules.imports.models.InventoryImport`):**
  Already tracks `id` (UUID), `organization_id` (FK -> `organizations.id`), `uploaded_by` (FK -> `users.id`), `file_name`, `file_type` (`CSV | XLSX`), `status` (`ImportStatus`: `PROCESSING | COMPLETED | COMPLETED_WITH_ERRORS | FAILED`), `total_rows`, `imported_rows`, `new_parts_created`, `failed_rows`, `error_summary` (JSONB), `created_at`, and `completed_at`.
- **`inventory` (`app.modules.inventory.models.Inventory`):**
  Enforces `UniqueConstraint("organization_id", "part_id", "condition", name="uq_inventory_org_part_cond")`, non-negative `available_quantity` and `reserved_quantity`, `reserved_quantity <= available_quantity`, non-negative `unit_price`, optional `import_id` FK (`ON DELETE SET NULL`), `original_part_number`, `original_name`, `warehouse_location`, `verification_status`, and `last_verified_at`. Computed property `free_quantity` equals `max(0, available_quantity - reserved_quantity)`.
- **`parts` & `part_aliases` (`app.modules.normalization.models`):**
  Maintain canonical part identity cleanly separated from organization stock. Phase 4 (`rules.py`, `attributes.py`, `search/service.py`) already implements deterministic part-number/manufacturer normalization, unit conversion, exact/alias/manufacturer-qualified matching, FTS/fuzzy candidate discovery, and compatibility classification.

### 1.2 Identified Gaps
1. No staging model (`inventory_import_rows`) to hold parsed rows, normalized representations, row validation outcomes, match candidates, and manual overrides prior to live stock commitment.
2. `InventoryImport` lacks file provenance (`file_size_bytes`, `file_sha256`), detected headers, column mapping configuration, workflow state (`UPLOADED` -> `PREVIEW_READY` -> `APPROVED` -> `COMPLETED`), approval metadata, idempotency token, and extended counts (`valid_rows`, `warning_rows`, `duplicate_rows`, `manual_review_rows`).
3. No file upload parser, flexible column-mapping engine, row validator, preview diff engine, atomic idempotent execution processor, REST API router (`/api/v1/imports/*`), or frontend onboarding wizard (`/inventory/import`).

---

## 2. Proposed Import Pipeline & Lifecycle

```
Upload (CSV/XLSX)
   │  validate extension, magic bytes/encoding, size/row limits, duplicate/missing headers
   ▼
Parsed Staging Rows (inventory_import_rows)
   │  auto-detect column mapping; allow manual remapping without re-uploading
   ▼
Normalize & Validate
   │  Phase 4 rules.py + attributes.py normalization (preserve raw values)
   │  row classification: VALID | WARNING | INVALID | DUPLICATE | MANUAL_REVIEW
   ▼
Canonical Part Identity Resolution
   │  1) Exact Canonical PN -> 2) Registered Alias -> 3) Explicit Manufacturer-Qualified
   │  4) FTS / pg_trgm Fuzzy Discovery ONLY (never auto-merged; requires manual review)
   │  Optional explicit opt-in new canonical Part creation (never silent duplicate creation)
   ▼
Preview & Manual Review
   │  inspect parsed rows, mappings, matches, expected INSERT/UPDATE/SKIP stock diffs
   │  apply row overrides (select candidate Part ID, mark SKIP, approve new Part, edit qty/price)
   ▼
Approve & Execute (Transaction + Idempotency + Org Lock)
   │  process only APPROVED/VALID/WARNING rows with resolved action != SKIP
   │  preserve reserved_quantity, reject new available_quantity < reserved_quantity
   │  update Inventory (import_id, last_verified_at) + finalize InventoryImport counters
```

---

## 3. Data Mapping, Quantities & Safety Semantics

- **Canonical Part Separation:** Organization uploads **never** overwrite canonical `Part` records. Supplier part numbers and descriptions remain on `Inventory.original_part_number` and `Inventory.original_name` and on staging rows (`raw_data`).
- **Fuzzy Safety:** Phase 4 fuzzy matches are surfaced solely as `CANDIDATES` for human review (`MANUAL_REVIEW`) and are never automatically linked as exact replacements.
- **Quantity & Reservation Protection:**
  - Uploaded supplier stock represents `available_quantity` (or configurable `REPLACE` vs `ADD` update mode defaulting to `REPLACE` for supplier catalog snapshots).
  - Existing `Inventory.reserved_quantity` is strictly preserved. If a proposed update would reduce `available_quantity` below active `reserved_quantity`, that row fails safely at validation/execution time without corrupting other valid rows.
- **Organization Isolation:**
  - Every `InventoryImport` and `InventoryImportRow` is bound to `organization_id` derived exclusively from JWT `current_user.organization_id`.
  - Every read/update/preview/approve/execute endpoint enforces `ensure_org_access(current_user, import_job.organization_id, allow_network_admin=False)` (plus `VerificationStatus.VERIFIED` required to commit live network inventory).
  - Duplicate imports or concurrent executions are prevented by workflow state guards, execution lock/check, and an execution idempotency check so repeated execution does not double-count stock.

---

## 4. Planned Checkpoints (5.2 – 5.11)
- **5.2:** Extend `InventoryImport` cleanly and add `InventoryImportRow` + Alembic migration (preserve existing `ImportStatus` values).
- **5.3:** Secure CSV/XLSX parser (`csv` + `openpyxl`), encoding fallback, size/row limits, header hygiene.
- **5.4:** Flexible supplier column auto-detection + manual remapping + Phase 4 normalization.
- **5.5:** Row-level validator (`VALID`, `WARNING`, `INVALID`, `DUPLICATE`, `MANUAL_REVIEW`) with isolated row error reporting.
- **5.6:** Phase 4 exact/alias/mfg matching + fuzzy candidate suggestions + safe explicit new `Part` creation.
- **5.7:** Zero-side-effect preview summary, row filtering/pagination, manual overrides & approval state.
- **5.8:** Transactional idempotent execution preserving `reserved_quantity`, partial-failure safety, and concurrency protection.
- **5.9:** Authenticated FastAPI endpoints under `/api/v1/imports/*` and `/api/imports/*`.
- **5.10:** Next.js `/inventory/import` wizard + navigation unlock + shared API client integration.
- **5.11:** Comprehensive integration/regression tests, documentation finalization, and Phase 5 PR targeting `phase-4`.
