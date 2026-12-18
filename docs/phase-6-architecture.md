# PartSync Phase 6 — Supplier Discovery, Nearby Inventory, and Procurement Network Architecture

**Status:** Design & Audit Baseline (Checkpoint 6.1)  
**Branch:** `phase-6` (stacked on `phase-5`)  
**Scope:** Checkpoints 6.1–6.12

---

## 1. Existing System Audit (Phases 1–5)

### 1.1 Organization & Verification Model
- **Model:** `app.modules.organizations.models.Organization` (`organizations` table)
- **Existing Columns:**
  - Identity: `id` (UUID), `name`, `org_type` (`FACTORY`, `SUPPLIER`, `REPAIR_SHOP`, `NETWORK_ADMIN`), `verification_status` (`PENDING`, `VERIFIED`, `REJECTED`, `SUSPENDED`), `verified_at`, `verified_by`.
  - Public location fields: `city`, `state`, `country`, `latitude`, `longitude`, `location` (`Geography(POINT, 4326)` with GIST index `idx_orgs_location`).
  - Private organization fields (excluded from `OrganizationPublic`): `address`, `contact_email`, `contact_phone`.
- **Audit Gaps for Supplier Discovery:**
  - No explicit discoverability flag (`is_discoverable`), supplier bio/description (`public_description`), supplier categories (`supplier_categories`), public contact opt-in flags/fields, or coordinate-privacy flag (`hide_exact_coordinates` / location precision) exist yet.
  - `latitude`/`longitude` are currently returned directly on `OrganizationPublic`; when `hide_exact_coordinates` is enabled by a supplier, exact coordinates must be masked while still permitting server-side distance calculation and city/region-level display.

### 1.2 Inventory, Free Quantity & Visibility Rules
- **Model:** `app.modules.inventory.models.Inventory` (`inventory` table)
- **Quantities:**
  - `available_quantity`: total physically tracked units.
  - `reserved_quantity`: units locked by active reservations.
  - `free_quantity` (computed property): `max(0, available_quantity - reserved_quantity)`.
- **Verification & Status:**
  - `verification_status` (`UNVERIFIED`, `VERIFIED`, `FLAGGED`, `REMOVED`), `is_active`, `deleted_at`, `last_verified_at`.
  - Public/cross-org discovery MUST require BOTH `Organization.verification_status == VERIFIED` AND `Inventory.verification_status == VERIFIED` AND `Inventory.is_active == True` AND `Inventory.deleted_at IS NULL` AND `free_quantity > 0` (when filtering in-stock).
  - Cross-org discovery MUST expose `free_quantity` only — never `reserved_quantity` or raw total stock internals.

### 1.3 Search & Compatibility Engine (Phase 4)
- `app.modules.search.service.search_parts` provides:
  - Tiered exact canonical (`EXACT_CANONICAL`), registered alias (`EXACT_ALIAS`), manufacturer-qualified (`EXACT_MANUFACTURER`), PostgreSQL FTS (`FULL_TEXT`), and `pg_trgm` fuzzy (`FUZZY`) retrieval.
  - Technical compatibility classification (`EXACT`, `POTENTIAL_ALTERNATIVE`, `RELATED`, `INCOMPATIBLE`) via `app.modules.compatibility`.
  - Explainable ranking signals keeping `search_relevance`, `technical_compatibility`, `stock_availability`, `distance`, `price`, and `delivery_estimate` separated.
- **Integration Boundary:** Phase 6 stock discovery MUST NOT weaken Phase 4 matching or present fuzzy/potential-alternative results as guaranteed interchangeable replacements.

### 1.4 Existing Procurement Models & Notifications (Phase 2)
- `app.modules.procurement.models` contains Phase 2 tables:
  - `part_requests`, `supplier_offers`, `reservations`, `transactions`, and `notifications`.
- **Notification Table Reuse:** `notifications` (`Notification`) already provides `id`, `organization_id`, `user_id`, `notification_type`, `title`, `message`, `reference_type`, `reference_id`, `is_read`, `created_at` with FK relationships to `organizations` and `users`. Phase 6 procurement notifications will reuse `Notification` directly instead of creating a duplicate table.
- **Missing Structured B2B Procurement Entities:** Formal multi-supplier `rfqs`, `rfq_targets`, versioned `quotations` + `quotation_versions`, `purchase_orders`, and immutable `procurement_events` audit logs do not exist yet and will be added cleanly via sequential Alembic migrations from `404046e16057`.

---

## 2. Supplier Discovery & Geospatial Architecture

### 2.1 Supplier Visibility Rules
1. Eligible organization types for public supplier discovery: `SUPPLIER`, `REPAIR_SHOP`, and `FACTORY` only when explicitly discoverable (`is_discoverable = True` and verified). `NETWORK_ADMIN` organizations are never publicly listed as suppliers.
2. Public profiles expose: `id`, `name`, `org_type`, `verification_status`, `public_description`, `supplier_categories`, `supported_manufacturers` (derived from verified active inventory + optional supplier declarations), `city`, `state`, `country`, public location coordinates (omitted if `hide_exact_coordinates = True`), optional public contact channels (only when explicitly permitted), and verified statistics (active verified listings count, response metrics strictly derived from actual RFQ/quotation history when available).
3. Only `ORG_ADMIN` or `NETWORK_ADMIN` belonging to the organization (or platform admin) can update supplier profile settings via `PATCH /api/v1/suppliers/me`.

### 2.2 Location Search Strategy
- **PostgreSQL / PostGIS Path:**
  - Uses `Organization.location` (`Geography(POINT, 4326)`) backed by GIST index `idx_orgs_location`.
  - Uses `ST_DWithin(Organization.location, ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography, radius_km * 1000.0)` and `ST_Distance(...) / 1000.0` at database level so all organizations are never loaded into Python for geospatial filtering.
- **Fallback / Missing Coordinates & Privacy:**
  - City / state / country filter applies cleanly regardless of coordinate presence.
  - When `hide_exact_coordinates = True`, server computes `distance_km` (rounded) if buyer coordinates are given, while omitting raw `latitude`/`longitude` from public payloads and returning city/state/country granularity.
- **SQLite Unit Test Compatibility:**
  - Because SQLite lacks PostGIS, a deterministic dialect-aware repository path uses bounding-box + Haversine SQL/expression evaluation in unit tests, while PostgreSQL dialect compilation and Alembic offline SQL generation verify `ST_DWithin` / `ST_Distance` expressions. Live PostGIS runtime execution remains documented as requiring a PostgreSQL+PostGIS database if unavailable locally.

### 2.3 Stock Discovery Integration & Explainable Supplier Ranking
- Batch-loads matching parts from Phase 4 search + verified `Inventory` + `Organization` + empirical RFQ response summary in bounded queries (no N+1 per-row queries).
- Separated dimensions per supplier offer candidate:
  - `relevance_score` (`is_probability = False`)
  - `compatibility_classification` (`EXACT`, `POTENTIAL_ALTERNATIVE`, `RELATED`, `INCOMPATIBLE` — incompatible items are flagged clearly and never ranked as valid replacements)
  - `stock_availability` (`free_quantity`, `unit`, `condition`, `last_verified_at`)
  - `distance_km` (when buyer coordinates are available and supplier has coordinates)
  - `commercial` (`unit_price`, `currency` — shown only when supplier inventory has public pricing)
  - `response_metrics` (empirical response count / rate / average response hours only if verified RFQ history exists; `null` otherwise)
- Deterministic tie-breaking on `(priority_tier, composite_score DESC, distance_km ASC NULLS LAST, free_quantity DESC, organization_id ASC)`.

---

## 3. Procurement Network Lifecycles

### 3.1 RFQ Lifecycle (`rfqs` + `rfq_targets`)
- States: `DRAFT -> SENT -> RESPONSES_RECEIVED -> CLOSED`, or `DRAFT / SENT / RESPONSES_RECEIVED -> CANCELLED`.
- Buyers can target one or multiple verified suppliers (`rfq_targets` per supplier, tracking `PENDING`, `QUOTED`, `DECLINED`, `EXPIRED`).
- Supports `idempotency_key` scoped to buyer organization so retries return the original RFQ instead of creating duplicates.
- Derived identity: `buyer_organization_id` and `created_by_user_id` come strictly from the authenticated `CallerContext` JWT.
- RFQs never reserve or deduct supplier inventory.

### 3.2 Quotation Lifecycle (`quotations` + `quotation_versions`)
- States: `PENDING -> ACCEPTED / REJECTED / EXPIRED / WITHDRAWN`.
- Only targeted verified suppliers (and never the buyer organization itself) may submit or revise a quotation for an active (`SENT` or `RESPONSES_RECEIVED`) non-expired RFQ.
- Each revision increments `version_number` and appends an immutable `QuotationVersion` snapshot (`unit_price`, `currency`, `offered_quantity`, `lead_time_days`, `valid_until`, `condition`, `warranty_terms`, `notes`, `submitted_by_user_id`, `created_at`).
- Quotation submission does NOT auto-deduct inventory.

### 3.3 Quote Comparison & Selection
- Groups or checks currencies strictly: never converts currencies with invented FX rates; multi-currency comparisons flag `currency_mismatch = True` and compare safely within matching currency buckets.
- Surfaces compatibility status (`EXACT`, `POTENTIAL_ALTERNATIVE`, `RELATED`, `INCOMPATIBLE`) and warns clearly on incompatible or unvalidated quotes.
- Selecting a quotation enforces:
  - RFQ belongs to caller's buyer organization and is open (`SENT` or `RESPONSES_RECEIVED`).
  - Quotation belongs to that RFQ, is `PENDING`, and is not expired (`valid_until >= now`).
  - Single-winner lock: selecting quotation A automatically marks competing `PENDING` quotations on the same RFQ as `REJECTED` (or prevents double-selection), sets `selected_quotation_id`, and logs an immutable `ProcurementEvent`.

### 3.4 Purchase Order Lifecycle (`purchase_orders` + `procurement_events`)
- States:
  - `DRAFT -> SUBMITTED -> ACKNOWLEDGED -> PROCESSING -> SHIPPED -> DELIVERED -> COMPLETED`
  - `CANCELLED` (buyer before `SHIPPED`, or buyer/supplier mutual handling per role rules)
  - `REJECTED` (supplier on `SUBMITTED`)
- Unique human-readable `order_number` (e.g., `PO-YYYYMMDD-<seq/hex>`), `idempotency_key` scoped to buyer organization, currency/amount/quantity snapshots copied from the accepted quotation (or explicit draft creation), and immutable `ProcurementEvent` timeline for every transition.
- **Role Enforcement:**
  - Buyer transitions: create (`DRAFT`/`SUBMITTED`), `DRAFT -> SUBMITTED`, `DRAFT/SUBMITTED/ACKNOWLEDGED -> CANCELLED`, `DELIVERED -> COMPLETED`.
  - Supplier transitions: `SUBMITTED -> ACKNOWLEDGED`, `SUBMITTED -> REJECTED`, `ACKNOWLEDGED -> PROCESSING`, `PROCESSING -> SHIPPED`, `SHIPPED -> DELIVERED`.
  - Rejected quotes and expired quotations cannot generate POs. No payment gateway or card processing is included.

### 3.5 Notifications & Timeline (`notifications` + `procurement_events`)
- In-app notifications written into existing `notifications` table on:
  - RFQ sent to supplier(s)
  - Quotation submitted / revised for buyer
  - Quotation nearing expiry / expired notification trigger
  - PO submitted, acknowledged, rejected, processing, shipped, delivered, completed, or cancelled
- Strict scoping: users see only notifications belonging to their `organization_id` (and optionally matching `user_id` or org-wide broadcasts).

---

## 4. Planned Alembic Migrations & Checkpoint Plan

| Checkpoint | Deliverable Summary |
|---|---|
| **6.1** | Architecture & audit documentation (`docs/phase-6-architecture.md`) |
| **6.2** | `Organization` supplier profile/privacy columns migration + Supplier Profile & Discovery APIs |
| **6.3** | Geolocation nearby search (`geo.py`, PostGIS `ST_DWithin`/`ST_Distance`, city fallback, coordinate masking) |
| **6.4** | Stock discovery integration (`stock.py`, Phase 4 + verified `free_quantity`, zero N+1) |
| **6.5** | Explainable supplier ranking (`ranking.py`, multi-dimension scoring, deterministic tie-breakers) |
| **6.6** | `rfqs`, `rfq_targets`, `procurement_events` migration + Buyer RFQ endpoints |
| **6.7** | `quotations`, `quotation_versions` migration + Supplier Quotation endpoints |
| **6.8** | Quote comparison (no FX invention) & single-winner selection endpoints |
| **6.9** | `purchase_orders` migration + controlled PO state machine & audit history |
| **6.10** | Procurement notifications & order timeline APIs |
| **6.11** | Frontend Supplier Discovery, Search Integration, RFQ, Comparison, PO, & Notifications workspace |
| **6.12** | End-to-end integration tests, full regression validation, Phase 6 docs, push & PR to `phase-5` |
