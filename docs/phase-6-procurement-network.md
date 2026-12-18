# PartSync — Phase 6: Supplier Discovery, Nearby Inventory & Procurement Network

**Branch:** `phase-6` (stacked on `phase-5`)  
**Scope:** Checkpoints 6.1–6.12

---

## 1. Overview & Implemented Capabilities

Phase 6 transforms PartSync from a part-search and inventory-import core into an end-to-end B2B industrial spare-parts discovery and procurement network:

1. **Supplier Profiles & Privacy Controls (`app/modules/suppliers/service.py`)**
   - Public discovery for `VERIFIED` and `is_discoverable=True` `SUPPLIER`, `REPAIR_SHOP`, and `FACTORY` organizations (`ADMIN` organizations are excluded).
   - Strict separation between private organization details (`address`, `contact_email`, `contact_phone`) and opt-in public contacts (`show_public_contact`, `public_contact_email`, `public_contact_phone`).
   - Verified statistics (`active_verified_listings`, `total_free_units`, `distinct_verified_parts`) batch-loaded without N+1 queries.

2. **Geolocation & Nearby Supplier Search (`app/modules/suppliers/geo.py`)**
   - PostgreSQL/PostGIS path compiles `ST_DWithin` and `ST_Distance` directly against `Organization.location` (`Geography(POINT, 4326)`, GIST index `idx_orgs_location`).
   - SQLite test fallback evaluates bounding-box pre-filtering + Haversine great-circle distance.
   - Coordinate masking: when `hide_exact_coordinates=True`, raw `latitude`/`longitude` are omitted from public responses and `distance_km` is coarsened while retaining city/state/country discovery.

3. **Verified Stock Discovery & Explainable Ranking (`app/modules/suppliers/stock.py`, `ranking.py`)**
   - Integrates Phase 4 hybrid search & technical compatibility (`EXACT`, `POTENTIAL_ALTERNATIVE`, `RELATED`, `INCOMPATIBLE`) with Phase 5 verified inventory.
   - Exposes `free_quantity` ONLY — never `reserved_quantity`, `available_quantity`, or internal `warehouse_location`.
   - Explainable multi-factor ranking keeps `supplier_relevance_score`, `compatibility_classification`, `free_quantity`, `distance_km`, `unit_price`, `freshness_status`, and empirical `response_rate` separated (`is_probability=False`). Incompatible offers are capped and never ranked as valid recommendations.
   - Optional supplier deduplication (`POST /api/v1/suppliers/recommendations`) prevents duplicate supplier entries while reporting extra matching listings count.

4. **Buyer RFQs (`app/modules/procurement_network/rfq_service.py`)**
   - Lifecycle: `DRAFT -> SENT -> RESPONSES_RECEIVED -> CLOSED` (plus `CANCELLED`).
   - Single or multi-supplier outreach targeting only verified, discoverable external organizations.
   - Scoped `idempotency_key` prevents duplicate RFQ creation.
   - Suppliers only see their own `RFQTarget` record (never competing suppliers).

5. **Versioned Supplier Quotations (`app/modules/procurement_network/quotation_service.py`)**
   - Revisions preserve immutable `quotation_versions` snapshots (`v1`, `v2`, ...).
   - Evaluates technical compatibility via Phase 4 `compare_parts` when quoting alternative canonical parts.
   - Enforces RFQ open/non-expired status, future `valid_until`, withdrawal while `PENDING`, and never auto-deducts supplier stock.

6. **Multi-Currency Quote Comparison & Selection (`app/modules/procurement_network/comparison_service.py`)**
   - Never mixes currencies or fabricates exchange rates (`currency_mismatch` flag + per-currency price comparison).
   - Blocks `INCOMPATIBLE` and expired quotes from selection; single-winner selection automatically rejects competing `PENDING` quotes and closes the RFQ.

7. **Purchase Orders, Notifications & Timeline (`po_service.py`, `app/modules/notifications/`)**
   - Controlled state machine: `DRAFT -> SUBMITTED -> ACKNOWLEDGED -> PROCESSING -> SHIPPED -> DELIVERED -> COMPLETED` (plus `CANCELLED` / `REJECTED` per role).
   - Immutable `procurement_events` audit stream powers `GET /api/v1/purchase-orders/{po_id}/timeline`.
   - Reuses Phase 2 `notifications` table for organization-scoped in-app alerts + deduplicated expiring quotation warnings (no payment processing or fake email/SMS dispatch).

---

## 2. Database Migrations (Sequential from Phase 5 `404046e16057`)

| Revision | Parent | Description |
|---|---|---|
| `6b2001a1b2c3` | `404046e16057` | Add supplier discovery, categories, manufacturers, and privacy columns to `organizations` |
| `6c6002a1b2c3` | `6b2001a1b2c3` | Create `rfqs`, `rfq_targets`, and `procurement_events` tables |
| `6d7003a1b2c3` | `6c6002a1b2c3` | Create `quotations` and `quotation_versions` tables |
| `6e9004a1b2c3` | `6d7003a1b2c3` | Create `purchase_orders` table |

---

## 3. REST API Summary (`/api/v1/*`, with `/api/*` compatibility aliases)

| Endpoint | Auth | Purpose |
|---|---|---|
| `GET /api/v1/suppliers` | Optional | Search & filter verified discoverable suppliers |
| `GET /api/v1/suppliers/nearby` | Optional | Radius/location-sorted supplier discovery |
| `GET /api/v1/suppliers/me`, `PATCH /api/v1/suppliers/me` | Required (`ORG_ADMIN` for PATCH) | Manage supplier discoverability & coordinate/contact privacy |
| `GET /api/v1/suppliers/{supplier_id}` | Optional | View sanitized verified supplier profile |
| `GET/POST /api/v1/suppliers/stock-discovery` | Required | Integrated part search + verified free stock availability |
| `POST /api/v1/suppliers/recommendations` | Required | Deduplicated explainable supplier recommendations |
| `POST/GET /api/v1/rfqs`, `GET /api/v1/rfqs/{id}` | Required | Create (`idempotency_key`), list, and inspect RFQs |
| `POST /api/v1/rfqs/{id}/{send,cancel,close,decline}` | Required | Controlled RFQ transitions |
| `POST/GET /api/v1/rfqs/{id}/quotations` | Required | Submit/revise or inspect RFQ quotations |
| `GET /api/v1/quotations`, `GET/PUT /api/v1/quotations/{id}`, `POST /api/v1/quotations/{id}/{withdraw,reject}` | Required | Quotation history, revision, withdrawal, rejection |
| `GET /api/v1/rfqs/{id}/compare`, `POST /api/v1/rfqs/{id}/select-quotation` | Required | Multi-currency quote comparison & single-winner selection |
| `POST/GET /api/v1/purchase-orders`, `GET /api/v1/purchase-orders/{id}` | Required | Issue & inspect Purchase Orders |
| `POST /api/v1/purchase-orders/{id}/transition`, `GET /api/v1/purchase-orders/{id}/timeline` | Required | Role-enforced PO lifecycle transitions & combined audit timeline |
| `GET /api/v1/notifications`, `PATCH /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/read-all`, `POST /api/v1/notifications/check-expiring-quotes` | Required | In-app notifications & expiring-quote checks |

---

## 4. Frontend Workspace Routes (`frontend/src/app/(dashboard)/`)

- `/search` — Parts & Verified Supplier Stock Search + Explainable Ranking + Quick RFQ modal
- `/suppliers` & `/suppliers/[id]` — Verified Supplier Directory, Nearby filter, & Direct RFQ modal
- `/rfqs` & `/rfqs/[id]` — Buyer Outbound / Supplier Inbox, Quote Submission/Revision History, Multi-Currency Comparison Matrix, Winner Selection, & PO Creation
- `/orders` & `/orders/[id]` — Purchase Order Tracking, Role-Gated Transitions, Carrier Tracking, & Combined Timeline
- `/organization` — Organization Profile + Supplier Discovery & Privacy Settings card
- Top Shell (`app-shell.tsx`) — Live Unread Notification Bell dropdown

---

## 5. Verification Commands (Windows PowerShell)

```powershell
# Backend Python compilation & Alembic offline SQL/head checks
Set-Location backend
.\.venv\Scripts\python.exe -m compileall app tests
.\.venv\Scripts\python.exe -m alembic heads
.\.venv\Scripts\python.exe -m pytest tests/test_migrations.py -q

# Backend SQLite behavioral + E2E + regression suite (excludes live-PostgreSQL health & offline migration tests)
$env:DATABASE_URL="sqlite://"
.\.venv\Scripts\python.exe -m pytest -q --ignore=tests/test_migrations.py --ignore=tests/test_health.py

# Frontend TypeScript, ESLint, and production build
Set-Location ..\frontend
.\node_modules\.bin\tsc.cmd --noEmit
npm.cmd run lint
npm.cmd run build
```

> [!NOTE]
> Live PostgreSQL 15+ / PostGIS (`ST_DWithin`, `ST_Distance`) and `pg_trgm` runtime execution were not run locally because PostgreSQL is not active in the local environment; PostgreSQL SQL compilation (`test_postgis_expressions_compile_for_postgresql_dialect`), Alembic PostgreSQL DDL generation (`test_migrations.py`), and Haversine geospatial fallback behavior were validated instead.
