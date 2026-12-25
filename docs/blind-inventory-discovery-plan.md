# Blind Inventory Discovery — Architecture Analysis & Implementation Plan

**Status:** Planning Complete (No Code Modified)  
**Branch:** `feat/blind-inventory-discovery`

---

## 1. Current Architecture Summary

PartSync is a **modular monolith** backed by PostgreSQL 17 + PostGIS + `pg_trgm` + Full-Text Search, with an independently runnable Next.js 15 App Router frontend:

1. **Frontend Architecture & Navigation:**
   - Next.js 15 App Router (`frontend/src/app/`) with `(auth)` routes (`/login`, `/register`) and `(dashboard)` routes (`/dashboard`, `/search`, `/suppliers`, `/suppliers/[id]`, `/rfqs`, `/rfqs/[id]`, `/orders`, `/orders/[id]`, `/shipments`, `/shipments/[id]`, `/inventory/import`, `/organization`, `/admin`).
   - Role-based sidebar navigation is generated in `frontend/src/lib/navigation.ts` (`getNavigationItems(user)`) and rendered inside `frontend/src/components/layout/app-shell.tsx`, which also polls/lists org-scoped notifications.
   - All REST calls go through `frontend/src/lib/api.ts` using Bearer JWTs managed by `frontend/src/components/auth/auth-provider.tsx`.
   - `frontend/src/app/(dashboard)/search/page.tsx` calls `POST /api/v1/suppliers/stock-discovery` (returning unmasked supplier profiles, free quantities, distance, compatibility classification, and a quick-RFQ dialog).

2. **Backend Architecture & API Structure:**
   - FastAPI entrypoint `backend/app/main.py` mounts 9 routers under `/api/v1` (most also mounted at `/api`): `auth`, `organizations`, `inventory`, `imports`, `search`, `suppliers`, `procurement_network`, `logistics`, and `notifications`.

3. **Authentication & Authorization:**
   - Stateless `HS256` JWTs + Argon2/bcrypt hashing.
   - `backend/app/modules/auth/dependencies.py` provides `get_current_user`, `get_optional_current_user`, and `require_roles(...)` (`ORG_USER`, `ORG_ADMIN`, `NETWORK_ADMIN`).
   - `backend/app/core/rbac.py` provides `ensure_org_access(...)` and `ensure_owner_or_admin(...)` for cross-organization isolation.

4. **Organization & User Management:**
   - `backend/app/modules/organizations/models.py` stores `Organization` (`org_type`, `verification_status`, PostGIS `location` `Geography(POINT, 4326)`, and existing privacy flags: `is_discoverable`, `hide_exact_coordinates`, `show_public_contact`, `public_contact_email`, `public_contact_phone`) plus `VerificationLog`.
   - `backend/app/modules/suppliers/service.py` (`build_public_supplier_profile`) already sanitizes coordinates (`mask_distance_for_privacy`) and contact details, **but still exposes `id`, `name`, `city`, `state`, and `org_type`** whenever `is_discoverable=True`.

5. **Inventory Models & Relationships:**
   - `backend/app/modules/inventory/models.py` separates organization-owned `Inventory` (`organization_id`, `part_id`, `condition`, `available_quantity`, `reserved_quantity`, `unit_price`, `currency`, `warehouse_location`, `verification_status`, `last_verified_at`, `free_quantity` property) from canonical `Part`.
   - All `Inventory` listings of `VERIFIED` + `is_discoverable` organizations are currently exposed to `search` and `suppliers/stock-discovery` without per-listing blind/private visibility tiers.

6. **Canonical Part Identity & Inventory Normalization:**
   - `backend/app/modules/normalization/models.py` defines `Part` and `PartAlias` (`pg_trgm` GIN indexes, JSONB `specs`, FTS `search_vector`).
   - `backend/app/modules/imports/service.py` stages, maps, normalizes, matches, previews, and executes CSV/XLSX imports into `Inventory`.

7. **Search & Compatibility Engine:**
   - `backend/app/modules/search/service.py` and `backend/app/modules/search/router.py` implement `/search/parts`, `/search/exact`, and `/search/compare` using `backend/app/modules/compatibility/service.py` (`EXACT`, `POTENTIAL_ALTERNATIVE`, `RELATED`, `INCOMPATIBLE` with `requires_engineering_validation`).
   - `backend/app/modules/suppliers/stock.py` (`discover_supplier_stock`) combines `search_parts_for_api`, PostGIS distance, freshness, and explainable ranking.

8. **Procurement Requests & Supplier Offers:**
   - Active workflow lives in `backend/app/modules/procurement_network/models.py` and `backend/app/modules/procurement_network/rfq_service.py`: `RFQ` → `RFQTarget` (currently requires a known `supplier_organization_id`) → `Quotation` / `QuotationVersion` → `PurchaseOrder` / `PurchaseOrderItem` → `ProcurementEvent`.
   - `backend/app/modules/notifications/service.py` creates org-scoped `Notification` records (from `procurement/models.py`).
   - Note: `PartRequest`, `SupplierOffer`, `Reservation`, `Transaction` in `backend/app/modules/procurement/models.py` are dormant Phase 2 models without active routers.

9. **Stock Reservation & Inventory Transactions:**
   - `backend/app/modules/logistics/inventory_reconciliation.py` handles atomic row-locked stock reservation (`SELECT ... FOR UPDATE`), dispatch deduction, and cancellation restocking via `InventoryFulfilmentMovement` when `Shipment` items are allocated/dispatched/cancelled.

10. **Migrations & Testing Structure:**
    - Linear 8-migration Alembic chain ending at `7a2001a1b2c3 (head)`.
    - 43 pytest files in `backend/tests/` (`136 passed, 1 skipped`).

---

## 2. Where Blind Inventory Discovery Should Integrate

**Core Concept:** Allow organizations (especially peer Factories or cautious Suppliers) to list sensitive or surplus stock in **Blind Mode**—so PartSync's existing search, compatibility, and geospatial engine can **discover that matching stock exists nearby** and allow buyers to send an **anonymized inquiry/RFQ**, **without revealing** the holding organization's identity (`organization_id`, `name`, exact `address`/`coordinates`, `contact_email`, `warehouse_location`, or raw `unit_price`/exact `available_quantity` if masked) until the holder explicitly **opts in / reveals** by responding with a quotation or accepting an inquiry.

Integration points (reusing existing systems, zero duplication):
- **Inventory & Imports:** Extend `Inventory` visibility (and import defaults/mapping) so listings can be `PUBLIC`, `BLIND` (discoverable anonymously), or `PRIVATE` (never shown in network discovery).
- **Search & Stock Discovery (`search/service.py`, `suppliers/stock.py`):** Return anonymized holder metadata (opaque `blind_token`, coarse distance band such as `10–25 km`, compatibility tier, and availability band like `In Stock (Sufficient)`) for `BLIND` listings.
- **Procurement & Notifications (`procurement_network/rfq_service.py`, `notifications/service.py`):** A buyer initiates a blind inquiry / blind RFQ targeting the opaque `blind_token`. PartSync resolves the target server-side, creates a targeted `RFQTarget` + `Notification` for the holder, and **only reveals** the holder's identity to the buyer when the holder responds with a `Quotation` (declining keeps identity permanently hidden). Once revealed, the standard `Quotation` → `PurchaseOrder` → `Shipment` (`InventoryFulfilmentMovement`) pipeline executes unchanged.

---

## 3. Relevant Existing Files & Components

- **Backend Models & Migrations:** `backend/app/modules/inventory/models.py`, `backend/app/modules/organizations/models.py`, `backend/app/modules/procurement_network/models.py`, `backend/app/db/enums.py`, `backend/app/db/models.py`
- **Backend Services & Routers:** `backend/app/modules/search/service.py`, `backend/app/modules/search/repository.py`, `backend/app/modules/suppliers/stock.py`, `backend/app/modules/suppliers/service.py`, `backend/app/modules/suppliers/geo.py`, `backend/app/modules/procurement_network/rfq_service.py`, `backend/app/modules/notifications/service.py`, `backend/app/modules/inventory/router.py`, `backend/app/modules/imports/service.py`
- **Frontend:** `frontend/src/lib/navigation.ts`, `frontend/src/lib/api.ts`, `frontend/src/types/api.ts`, `frontend/src/app/(dashboard)/search/page.tsx`, `frontend/src/app/(dashboard)/rfqs/page.tsx`, `frontend/src/app/(dashboard)/rfqs/[id]/page.tsx`, `frontend/src/app/(dashboard)/organization/page.tsx`

---

## 4. Database Entities: Reused vs. New

### Reused Entities (minimal additive columns)
- **`Inventory`:** Add `visibility_mode` (`PUBLIC` | `BLIND` | `PRIVATE`, default `PUBLIC`).
- **`Organization`:** Reuse `is_discoverable`, `hide_exact_coordinates`, `show_public_contact`; optionally add `default_inventory_visibility` (`PUBLIC` | `BLIND` | `PRIVATE`).
- **`RFQ` & `RFQTarget`:** Add `is_blind` (`bool`, default `false`) on `RFQ` and `is_identity_revealed` (`bool`, default `true` for normal RFQs, `false` for blind targets until supplier quotes/reveals) + `revealed_at` on `RFQTarget`.
- **`Part`, `PartAlias`, `Quotation`, `PurchaseOrder`, `Shipment`, `InventoryFulfilmentMovement`, `Notification`:** Reused as-is.

### Required New Database Entity
- **`BlindDiscoveryInquiry` (`blind_discovery_inquiries` table):**
  - Maps opaque server-generated `blind_token` ↔ `(buyer_org_id, inventory_id, supplier_org_id, part_id, rfq_id, status: PENDING | REVEALED | DECLINED | EXPIRED, expires_at, created_at)`.
  - Prevents leaking real `inventory_id` or `supplier_organization_id` in search results, resists cross-query correlation, and supports rate-limiting and audit logging.

---

## 5. Required API Endpoints

- **Visibility Management (extending existing Inventory/Import/Org APIs):**
  - `PATCH /api/v1/inventory/{inventory_id}` — update `visibility_mode` (`PUBLIC` | `BLIND` | `PRIVATE`).
  - `PATCH /api/v1/suppliers/me` or `PATCH /api/v1/organizations/me` — update `default_inventory_visibility`.
- **Blind Search & Discovery (integrated into existing search/stock-discovery):**
  - `POST /api/v1/suppliers/stock-discovery` & `POST /api/v1/search/parts` — include `BLIND` inventory as sanitized blind offers (`is_blind: true`, `blind_token`, masked holder label, coarse distance band, banded availability, no `supplier.id`, `name`, `latitude`, `longitude`, `inventory_id`, or `unit_price`).
- **Blind Inquiry & Reveal Workflow:**
  - `POST /api/v1/blind-discovery/inquiries` (or `POST /api/v1/rfqs/blind`) — Buyer submits `blind_token`, `required_quantity`, `urgency`, `technical_notes`; server creates `RFQ` (`is_blind=True`) + `RFQTarget` (`is_identity_revealed=False`) and notifies holder.
  - `GET /api/v1/blind-discovery/inquiries` — Holder views incoming blind inquiries; Buyer views sent blind inquiries (holder masked until revealed).
  - `POST /api/v1/blind-discovery/inquiries/{id}/respond` (or existing `POST /api/v1/rfqs/{rfq_id}/quotations` + `POST /api/v1/rfqs/{rfq_id}/decline`) — Submitting a quotation sets `is_identity_revealed=True` and enters standard Quote Comparison → PO → Shipment flow; declining keeps identity permanently hidden.

---

## 6. Potential Security & Data Leakage Risks

1. **ID / Foreign-Key Leakage:** Never return `supplier.id`, `inventory_id`, `warehouse_location`, `original_name`, or `original_part_number` on `BLIND` listings or unrevealed `RFQTarget`s.
2. **Trilateration via Exact `distance_km`:** Quantize blind distances into coarse bands (e.g. `< 10 km`, `10–25 km`, `25–50 km`, `50+ km`) and omit `latitude`/`longitude`.
3. **Quantity & Price Fingerprinting:** Return banded availability and omit `unit_price` until reveal; exclude `BLIND` inventory from `SupplierStatistics` (`active_verified_listings`, `total_free_units`).
4. **Enumeration / Spam Inquiries:** Rate-limit per buyer org, require verified buyer org status, allow holder to decline without revealing identity.
5. **Cross-Org Access on `RFQ` / `Quotation` Endpoints:** Enforce `RFQTarget.is_identity_revealed` in `rfq_service.py` (`_build_rfq_response`) and `quotation_service.py`.

---

## 7. Phase-by-Phase Technical Implementation Plan

- **Phase B1 — Schema, Enums & Privacy Migration:**
  - Add `InventoryVisibility` enum (`PUBLIC`, `BLIND`, `PRIVATE`) to `db/enums.py`.
  - Add `visibility_mode` to `Inventory`, `default_inventory_visibility` to `Organization`, `is_blind` to `RFQ`, `is_identity_revealed` / `revealed_at` to `RFQTarget`, and create `blind_discovery_inquiries` via a new Alembic migration.
- **Phase B2 — Inventory Visibility & Import Support:**
  - Update `inventory/schemas.py`, `inventory/service.py`, and `imports/service.py` for `PUBLIC` / `BLIND` / `PRIVATE`.
  - Exclude `BLIND` and `PRIVATE` listings from `SupplierStatistics` in `suppliers/service.py`.
- **Phase B3 — Blind Search & Anonymization Layer:**
  - Update `search/repository.py`, `search/service.py`, and `suppliers/stock.py` to return anonymized blind offers with coarse distance bands, banded stock status, and opaque `blind_token`s, while excluding `PRIVATE` listings completely.
- **Phase B4 — Blind Inquiry, Reveal & Notification Flow:**
  - Create `app/modules/blind_discovery/` orchestrating `rfq_service`, `quotation_service`, and `notifications/service`; mask unrevealed `RFQTarget`s and reveal only on quotation submission.
- **Phase B5 — Frontend Integration:**
  - Update `frontend/src/types/api.ts` and `frontend/src/lib/api.ts`; add visibility controls in `/inventory/import` and `/organization`, anonymized blind cards + "Send Blind Inquiry" in `/search`, and blind-inquiry response UI in `/rfqs` and `/rfqs/[id]`.
- **Phase B6 — Security, Leakage & End-to-End Validation:**
  - Add pytest suites verifying zero PII/ID/coordinate/exact-distance/stats leakage for `BLIND` & `PRIVATE` stock, reveal-on-quote, decline-without-reveal, and full PO + `InventoryFulfilmentMovement` reservation after reveal.
