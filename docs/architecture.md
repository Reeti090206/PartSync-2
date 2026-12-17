# PartSync — System Architecture

## 1. Overview

PartSync is an Industrial Spare Parts Intelligence Network built as a **modular monolith**. It connects four types of organizations—**Factory**, **Supplier/Dealer**, **Repair Shop**, and **Network Administrator**—to discover unused spare parts across disconnected warehouses, normalize heterogeneous Excel/CSV inventories into canonical part identities, evaluate technical compatibility, locate nearby stock geospatially, and execute safe procurement and stock reservation workflows.

The system consists of two independently runnable applications backed by a single PostgreSQL + PostGIS database:

1. **Next.js Frontend** (TypeScript, Tailwind CSS, shadcn/ui, Leaflet, Recharts)
2. **FastAPI Backend** (Python, Pydantic, SQLAlchemy, Pandas, OpenPyXL)
3. **PostgreSQL Database** (PostGIS, Full-Text Search, `pg_trgm`)

---

## 2. High-Level System Diagram

```
+-------------------------------------------------------------------+
|                        Next.js Frontend                           |
|  (App Router, TypeScript, Tailwind CSS, shadcn/ui, Leaflet,       |
|   Recharts)                                                       |
+-------------------------------------------------------------------+
                                  |
                                  | HTTPS / REST (JSON + JWT Bearer)
                                  v
+-------------------------------------------------------------------+
|                     FastAPI Modular Monolith                      |
|                                                                   |
|  +------------------+  +-------------------+  +----------------+  |
|  |  Auth Module     |  | Organization      |  | Analytics      |  |
|  |  (JWT, Argon2/   |  | Module            |  | Module         |  |
|  |   bcrypt)        |  | (Verification)    |  | (KPIs, Alerts) |  |
|  +------------------+  +-------------------+  +----------------+  |
|                                                                   |
|  +------------------+  +-------------------+  +----------------+  |
|  | Inventory Import |  | Part Normalization|  | Inventory      |  |
|  | Module           |  | Module            |  | Module         |  |
|  | (Pandas/OpenPyXL)|  | (Canonical/Alias) |  | (Stock CRUD)   |  |
|  +------------------+  +-------------------+  +----------------+  |
|                                                                   |
|  +------------------+  +-------------------+  +----------------+  |
|  | Hybrid Search    |  | Compatibility     |  | Geospatial     |  |
|  | Module           |  | Module            |  | Module         |  |
|  | (Exact+FTS+Trgm) |  | (Spec Diff/Class) |  | (PostGIS Dist) |  |
|  +------------------+  +-------------------+  +----------------+  |
|                                                                   |
|  +-------------------------------------------------------------+  |
|  | Procurement Module                                          |  |
|  | (Part Requests -> Supplier Offers -> Reservations -> Txns   |  |
|  |  + Notifications)                                           |  |
|  +-------------------------------------------------------------+  |
+-------------------------------------------------------------------+
                                  |
                                  | SQLAlchemy (psycopg / asyncpg)
                                  v
+-------------------------------------------------------------------+
|                    PostgreSQL + PostGIS                           |
|  Extensions: postgis, pg_trgm, pgcrypto (or uuid-ossp)            |
|  12 Core Tables + Spatial/GIN/B-Tree Indexes                      |
+-------------------------------------------------------------------+
```

---

## 3. Architectural Principles & Constraints

- **Modular Monolith (No Microservices):** All 10 backend domain modules live inside a single FastAPI codebase under `backend/app/modules/`. Modules communicate via clean Python service interfaces and shared database transactions—never via internal HTTP calls or message brokers.
- **No Docker / No Containers:** PostgreSQL runs directly on the developer's Windows machine (or a shared remote PostgreSQL dev instance). Backend runs in a Python `venv`; frontend runs via Node.js (`npm`).
- **No Paid External AI APIs:** Part normalization, hybrid search, and compatibility classification are deterministic and rule/algorithm-based (regex/token normalization, PostgreSQL FTS, `pg_trgm` trigram similarity, structured JSONB attribute comparison).
- **Canonical vs. Local Inventory Separation:**
  - `parts` and `part_aliases` represent **network-wide canonical part identities** and known aliases.
  - `inventory` represents **organization-specific stock** (quantity, condition, price, original uploaded description, freshness timestamp) linked to a canonical `part_id`.
- **Safe Compatibility Intelligence:** Compatibility classification (`EXACT_MATCH`, `POTENTIAL_ALTERNATIVE`, `RELATED_COMPONENT`, `INCOMPATIBLE`) compares structured technical specifications (`specs` JSONB). A `POTENTIAL_ALTERNATIVE` (e.g., `6205-ZZ` vs. `6205-2RS`) is explicitly flagged as requiring engineering validation and is **never** marked automatically interchangeable.
- **Concurrency-Safe Reservations:** Stock reservation uses row-level locking (`SELECT ... FOR UPDATE`) and database `CHECK` constraints (`quantity_reserved <= quantity_available`) inside a single ACID transaction to prevent over-reservation.

---

## 4. Backend Module Responsibilities

| Module | Responsibility | Key Entities Owned / Touched |
|---|---|---|
| **Auth** | Registration, login, JWT issuance/validation, Argon2/bcrypt password hashing, RBAC dependencies | `users`, `organizations` |
| **Organization** | Organization profile CRUD, geolocation coordinates, admin verification workflow, audit logs | `organizations`, `verification_logs` |
| **Inventory** | Organization stock CRUD, quantity/price/freshness updates, low-stock & listing views | `inventory`, `parts` |
| **Inventory Import** | Excel (`.xlsx`) and CSV (`.csv`) parsing via Pandas/OpenPyXL, column mapping, validation, batch import tracking | `inventory_imports`, `inventory` |
| **Part Normalization** | Deterministic string cleaning, part number extraction, canonical part matching/creation, alias registration, missing spec handling | `parts`, `part_aliases` |
| **Hybrid Search** | Multi-stage search combining exact part number, alias lookup, PostgreSQL FTS (`tsvector`), `pg_trgm` fuzzy matching, and attribute filters | `parts`, `part_aliases`, `inventory`, `organizations` |
| **Compatibility** | Spec-by-spec comparison between requested part and candidate parts; classifies match tier and lists matching/conflicting/missing attributes | `parts` |
| **Geospatial** | PostGIS distance calculation (`ST_Distance` on `geography(Point, 4326)`), radius filtering, map pin projection, composite ranking | `organizations`, `inventory` |
| **Procurement** | Urgent part requests, eligible supplier matching, offer submission, offer acceptance, atomic reservation, transaction ledger, notifications | `part_requests`, `supplier_offers`, `reservations`, `transactions`, `notifications` |
| **Analytics** | Network-wide and organization-level KPIs: stock freshness, import stats, search/request volume, reservation fulfillment, admin overview | All tables (read-only aggregations) |

---

## 5. Core End-to-End Flows

### 5.1 Inventory Import & Normalization Flow
1. Organization user uploads `.xlsx` or `.csv` via `POST /api/v1/imports/upload`.
2. **Inventory Import Module** parses rows with Pandas/OpenPyXL, validates required columns, and creates an `inventory_imports` record (`PROCESSING`).
3. For each row, **Part Normalization Module**:
   - Preserves `original_description` and `original_part_number`.
   - Normalizes part number (uppercase, strips non-alphanumeric separators where appropriate while preserving standard hyphenation rules) and description tokens.
   - Looks up `parts` by normalized `part_number`, then `part_aliases`.
   - If matched, links to existing canonical `part_id`; if not, creates a new `parts` record (or flags for review if ambiguous) and adds an alias.
4. **Inventory Module** upserts the `inventory` row for `(organization_id, part_id, condition)` and records `last_verified_at`.
5. Import record is finalized (`COMPLETED` or `COMPLETED_WITH_ERRORS`) with row counts and error summary.

### 5.2 Discovery, Compatibility & Geospatial Search Flow
1. Factory user searches for `6205-2RS` (or description `"deep groove ball bearing 25x52x15"`) with optional radius (e.g., 50 km from MIHAN, Nagpur) and filters.
2. **Hybrid Search Module** executes:
   - Tier 1: Exact normalized `part_number` or `part_aliases` match.
   - Tier 2: PostgreSQL Full-Text Search (`ts_rank`) + `pg_trgm` similarity (`similarity()`) on descriptions and specs.
   - Tier 3: JSONB attribute filters (bore diameter, outer diameter, seal type, etc.).
3. **Compatibility Module** compares candidate parts against the target part's `specs` and assigns:
   - `EXACT_MATCH` (e.g., `6205-2RS` listed under varied descriptions)
   - `POTENTIAL_ALTERNATIVE` (e.g., `6205-ZZ` — same dimensions `25x52x15`, different seal type `ZZ` vs `2RS`; flagged `requires_engineering_validation = true`)
   - `RELATED_COMPONENT` / `INCOMPATIBLE`
4. **Geospatial Module** computes distance from the requesting factory's `location` (`ST_Distance`) to each holding organization's `location`, filters by radius, and ranks results by relevance, availability, distance, and stock freshness (`last_verified_at`).

### 5.3 Procurement & Reservation Flow
1. Factory Alpha (needs 4 units of `6205-2RS`, has 0) creates a `part_requests` record (`OPEN`).
2. Eligible nearby verified suppliers/factories/repair shops with stock (e.g., Factory Beta in Hingna MIDC with 3 units, Industrial Supplies in Butibori with 8 units) receive `notifications` and see the request.
3. Suppliers submit `supplier_offers` (offered quantity, unit price, lead time, notes).
4. Factory Alpha accepts an offer (`POST /api/v1/offers/{offer_id}/accept`).
5. Inside a single DB transaction (`SELECT ... FOR UPDATE` on `inventory`):
   - Verifies `quantity_available - quantity_reserved >= requested_qty`.
   - Increments `inventory.quantity_reserved`.
   - Creates `reservations` (`ACTIVE`) and `transactions` (`RESERVATION_CREATED`).
   - Updates `supplier_offers.status` (`ACCEPTED`) and `part_requests.status` (`PARTIALLY_FULFILLED` or `FULFILLED`).
   - Emits `notifications` to both parties.

---

## 6. Module Ownership for Four Independent Developers

To allow parallel development with minimal merge conflicts, the codebase is partitioned into 4 clear ownership tracks:

| Developer | Track | Backend Modules Owned | Frontend Areas Owned | Primary Entities |
|---|---|---|---|---|
| **Dev 1** | **Platform, Auth, Orgs & Admin** | `auth`, `organizations`, `analytics` + core DB/config/alembic setup | Auth pages (`/login`, `/register`), Org Profile, Admin Dashboard (`/admin`), Verification UI, Layout/Shell | `users`, `organizations`, `verification_logs`, `notifications` (shared read) |
| **Dev 2** | **Inventory, Import & Normalization** | `inventory`, `imports`, `normalization` | Inventory Management (`/inventory`), Excel/CSV Import Wizard (`/inventory/import`), Canonical Part Catalog (`/parts`) | `parts`, `part_aliases`, `inventory`, `inventory_imports` |
| **Dev 3** | **Search, Compatibility & Geospatial** | `search`, `compatibility`, `geospatial` | Parts Discovery Search (`/search`), Compatibility Diff View, Interactive Leaflet Map & Supplier Comparison | Read-heavy across `parts`, `part_aliases`, `inventory`, `organizations` |
| **Dev 4** | **Procurement, Reservations & Demo Seed** | `procurement` (requests, offers, reservations, transactions, notifications) + synthetic demo seeder | Procurement Requests (`/requests`), Offer Comparison, Reservation & Transaction Tracker (`/reservations`), Notifications Drawer | `part_requests`, `supplier_offers`, `reservations`, `transactions`, `notifications` |

### Shared Integration Rules
- **Shared Core (`backend/app/core/`, `backend/app/db/`):** Managed via agreed schema/contracts in Phase 0. Any schema or shared Pydantic model change requires agreement across all 4 developers.
- **Cross-Module Calls:** Modules import each other's `service.py` functions, never another module's `router.py` or raw SQL queries.
- **API Prefix:** All endpoints live under `/api/v1/...` as defined in `docs/api-contracts.md`.
