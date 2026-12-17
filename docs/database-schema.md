# PartSync — Database Schema

## 1. Database Engine & Required Extensions

- **Engine:** PostgreSQL 15+ (direct local or shared remote installation; **no Docker**)
- **Required Extensions:**
  ```sql
  CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()
  CREATE EXTENSION IF NOT EXISTS postgis;    -- geography(Point, 4326), ST_Distance, ST_DWithin
  CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- Trigram fuzzy matching & GIN/GiST indexes
  ```

All tables use **UUID primary keys** (`UUID DEFAULT gen_random_uuid()`) and timezone-aware timestamps (`TIMESTAMPTZ NOT NULL DEFAULT now()`).

---

## 2. Entity-Relationship Overview

```
organizations 1---* users
organizations 1---* inventory
organizations 1---* inventory_imports
organizations 1---* part_requests (as requester)
organizations 1---* supplier_offers (as supplier)
organizations 1---* reservations (as buyer & as supplier)
organizations 1---* verification_logs (target org)
organizations 1---* notifications

parts 1---* part_aliases
parts 1---* inventory
parts 1---* part_requests

inventory 1---* reservations
part_requests 1---* supplier_offers
supplier_offers 1---0..1 reservations
reservations 1---* transactions
```

---

## 3. Table Definitions

### 3.1 `organizations`
Stores factories, suppliers/dealers, repair shops, and the network admin organization.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `name` | `VARCHAR(200)` | `NOT NULL` | Organization legal/display name |
| `org_type` | `VARCHAR(30)` | `NOT NULL, CHECK (org_type IN ('FACTORY','SUPPLIER','REPAIR_SHOP','ADMIN'))` | |
| `verification_status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'PENDING', CHECK (verification_status IN ('PENDING','VERIFIED','REJECTED','SUSPENDED'))` | |
| `address` | `TEXT` | `NOT NULL` | Street / industrial estate address |
| `city` | `VARCHAR(100)` | `NOT NULL` | e.g., `Nagpur` |
| `state` | `VARCHAR(100)` | `NOT NULL` | e.g., `Maharashtra` |
| `country` | `VARCHAR(100)` | `NOT NULL, DEFAULT 'India'` | |
| `postal_code` | `VARCHAR(20)` | `NULL` | |
| `latitude` | `DOUBLE PRECISION` | `NOT NULL, CHECK (latitude BETWEEN -90 AND 90)` | |
| `longitude` | `DOUBLE PRECISION` | `NOT NULL, CHECK (longitude BETWEEN -180 AND 180)` | |
| `location` | `GEOGRAPHY(Point, 4326)` | `NOT NULL` | Derived from `(longitude, latitude)` |
| `contact_email` | `VARCHAR(255)` | `NOT NULL` | |
| `contact_phone` | `VARCHAR(50)` | `NULL` | |
| `is_synthetic` | `BOOLEAN` | `NOT NULL, DEFAULT false` | Must be `true` for demo seed records |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_orgs_location` (`GIST (location)`)
- `idx_orgs_type_status` (`BTREE (org_type, verification_status)`)

---

### 3.2 `users`
Application users belonging to an organization.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `organization_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `email` | `VARCHAR(255)` | `NOT NULL, UNIQUE` | Lowercased on write |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | Argon2 or bcrypt hash |
| `full_name` | `VARCHAR(150)` | `NOT NULL` | |
| `role` | `VARCHAR(30)` | `NOT NULL, CHECK (role IN ('ORG_USER','ORG_ADMIN','NETWORK_ADMIN'))` | |
| `is_active` | `BOOLEAN` | `NOT NULL, DEFAULT true` | |
| `last_login_at` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `uq_users_email` (`UNIQUE (email)`)
- `idx_users_org_id` (`BTREE (organization_id)`)

---

### 3.3 `parts`
Network-wide **canonical** spare part catalog. Strictly separated from organization inventory.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `canonical_part_number` | `VARCHAR(120)` | `NOT NULL, UNIQUE` | Normalized uppercase, e.g., `6205-2RS` |
| `name` | `VARCHAR(255)` | `NOT NULL` | Standardized name, e.g., `Deep Groove Ball Bearing 6205-2RS` |
| `category` | `VARCHAR(100)` | `NOT NULL` | e.g., `Bearings`, `Valves`, `Sensors`, `Belts` |
| `manufacturer` | `VARCHAR(120)` | `NULL` | Optional canonical brand/OEM |
| `description` | `TEXT` | `NULL` | Normalized technical description |
| `specs` | `JSONB` | `NOT NULL, DEFAULT '{}'::jsonb` | Structured attributes, e.g. `{"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"}` |
| `search_vector` | `TSVECTOR` | `GENERATED ALWAYS AS (...) STORED` | Full-text vector of `canonical_part_number`, `name`, `category`, `description` |
| `is_synthetic` | `BOOLEAN` | `NOT NULL, DEFAULT false` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `uq_parts_canonical_pn` (`UNIQUE (canonical_part_number)`)
- `idx_parts_search_vector` (`GIN (search_vector)`)
- `idx_parts_name_trgm` (`GIN (name gin_trgm_ops)`)
- `idx_parts_pn_trgm` (`GIN (canonical_part_number gin_trgm_ops)`)
- `idx_parts_specs` (`GIN (specs jsonb_path_ops)`)
- `idx_parts_category` (`BTREE (category)`)

---

### 3.4 `part_aliases`
Maps raw/vendor/legacy part numbers and description variants to a canonical `part_id`.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `part_id` | `UUID` | `NOT NULL, FK -> parts(id) ON DELETE CASCADE` | |
| `alias_part_number` | `VARCHAR(120)` | `NOT NULL` | Normalized alias string, e.g. `6205 2RS`, `6205-2RS1` |
| `alias_description` | `TEXT` | `NULL` | Raw description variant |
| `source_type` | `VARCHAR(30)` | `NOT NULL, DEFAULT 'IMPORT', CHECK (source_type IN ('IMPORT','MANUAL','SYSTEM'))` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Constraints & Indexes:**
- `uq_part_aliases_pn` (`UNIQUE (alias_part_number)`)
- `idx_part_aliases_part_id` (`BTREE (part_id)`)
- `idx_part_aliases_pn_trgm` (`GIN (alias_part_number gin_trgm_ops)`)
- `idx_part_aliases_desc_trgm` (`GIN (alias_description gin_trgm_ops)`)

---

### 3.5 `inventory`
Organization-specific stock listings referencing canonical `parts`.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `organization_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `part_id` | `UUID` | `NOT NULL, FK -> parts(id) ON DELETE RESTRICT` | |
| `original_part_number` | `VARCHAR(120)` | `NULL` | As uploaded by org |
| `original_name` | `TEXT` | `NOT NULL` | Preserved raw description/name from manual entry or import |
| `condition` | `VARCHAR(30)` | `NOT NULL, DEFAULT 'NEW', CHECK (condition IN ('NEW','REFURBISHED','SURPLUS_UNUSED','USED_TESTED'))` | |
| `available_quantity` | `INTEGER` | `NOT NULL, CHECK (available_quantity >= 0)` | Total physical stock listed |
| `reserved_quantity` | `INTEGER` | `NOT NULL, DEFAULT 0, CHECK (reserved_quantity >= 0 AND reserved_quantity <= available_quantity)` | Prevents over-reservation at DB level |
| `unit_price` | `NUMERIC(12, 2)` | `NULL, CHECK (unit_price IS NULL OR unit_price >= 0)` | |
| `currency` | `VARCHAR(3)` | `NOT NULL, DEFAULT 'INR'` | |
| `warehouse_location` | `VARCHAR(120)` | `NULL` | Optional bin/rack/bay label |
| `verification_status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'VERIFIED', CHECK (verification_status IN ('PENDING','VERIFIED','FLAGGED'))` | Inventory listing verification state |
| `last_verified_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | Stock freshness indicator |
| `import_id` | `UUID` | `NULL, FK -> inventory_imports(id) ON DELETE SET NULL` | |
| `is_synthetic` | `BOOLEAN` | `NOT NULL, DEFAULT false` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Constraints & Indexes:**
- `uq_inventory_org_part_cond` (`UNIQUE (organization_id, part_id, condition)`)
- `idx_inventory_part_id` (`BTREE (part_id)`)
- `idx_inventory_org_id` (`BTREE (organization_id)`)
- `idx_inventory_available_stock` (`BTREE (part_id) WHERE (available_quantity - reserved_quantity) > 0`)

---

### 3.6 `inventory_imports`
Audit log and status of uploaded Excel/CSV files.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `organization_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `uploaded_by` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE RESTRICT` | |
| `file_name` | `VARCHAR(255)` | `NOT NULL` | |
| `file_type` | `VARCHAR(10)` | `NOT NULL, CHECK (file_type IN ('CSV','XLSX'))` | |
| `status` | `VARCHAR(30)` | `NOT NULL, DEFAULT 'PROCESSING', CHECK (status IN ('PROCESSING','COMPLETED','COMPLETED_WITH_ERRORS','FAILED'))` | |
| `total_rows` | `INTEGER` | `NOT NULL, DEFAULT 0` | |
| `imported_rows` | `INTEGER` | `NOT NULL, DEFAULT 0` | |
| `new_parts_created` | `INTEGER` | `NOT NULL, DEFAULT 0` | |
| `failed_rows` | `INTEGER` | `NOT NULL, DEFAULT 0` | |
| `error_summary` | `JSONB` | `NOT NULL, DEFAULT '[]'::jsonb` | Array of `{row, reason}` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `completed_at` | `TIMESTAMPTZ` | `NULL` | |

**Indexes:**
- `idx_imports_org_created` (`BTREE (organization_id, created_at DESC)`)

---

### 3.7 `part_requests`
Urgent or standard procurement requests created by a Factory.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `requester_org_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `created_by` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE RESTRICT` | |
| `part_id` | `UUID` | `NULL, FK -> parts(id) ON DELETE SET NULL` | Canonical part if identified |
| `requested_part_number` | `VARCHAR(120)` | `NOT NULL` | |
| `requested_description` | `TEXT` | `NULL` | |
| `quantity_needed` | `INTEGER` | `NOT NULL, CHECK (quantity_needed > 0)` | |
| `quantity_fulfilled` | `INTEGER` | `NOT NULL, DEFAULT 0, CHECK (quantity_fulfilled >= 0)` | |
| `urgency` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'HIGH', CHECK (urgency IN ('LOW','MEDIUM','HIGH','CRITICAL'))` | |
| `max_distance_km` | `INTEGER` | `NOT NULL, DEFAULT 100, CHECK (max_distance_km > 0)` | |
| `allow_alternatives` | `BOOLEAN` | `NOT NULL, DEFAULT false` | Requires engineering review if true |
| `status` | `VARCHAR(30)` | `NOT NULL, DEFAULT 'OPEN', CHECK (status IN ('OPEN','PARTIALLY_FULFILLED','FULFILLED','CANCELLED','EXPIRED'))` | |
| `needed_by` | `TIMESTAMPTZ` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_requests_requester` (`BTREE (requester_org_id, status)`)
- `idx_requests_part_status` (`BTREE (part_id, status)`)

---

### 3.8 `supplier_offers`
Offers submitted by suppliers, dealers, repair shops, or surplus factories against a `part_requests` row.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `request_id` | `UUID` | `NOT NULL, FK -> part_requests(id) ON DELETE CASCADE` | |
| `supplier_org_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `inventory_id` | `UUID` | `NOT NULL, FK -> inventory(id) ON DELETE RESTRICT` | |
| `submitted_by` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE RESTRICT` | |
| `offered_quantity` | `INTEGER` | `NOT NULL, CHECK (offered_quantity > 0)` | |
| `unit_price` | `NUMERIC(12, 2)` | `NOT NULL, CHECK (unit_price >= 0)` | |
| `currency` | `VARCHAR(3)` | `NOT NULL, DEFAULT 'INR'` | |
| `lead_time_hours` | `INTEGER` | `NOT NULL, DEFAULT 24, CHECK (lead_time_hours >= 0)` | |
| `is_alternative` | `BOOLEAN` | `NOT NULL, DEFAULT false` | True if offering e.g. `6205-ZZ` for `6205-2RS` |
| `notes` | `TEXT` | `NULL` | |
| `status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'PENDING', CHECK (status IN ('PENDING','ACCEPTED','REJECTED','WITHDRAWN'))` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_offers_request_status` (`BTREE (request_id, status)`)
- `idx_offers_supplier` (`BTREE (supplier_org_id, status)`)

---

### 3.9 `reservations`
Stock reservations created when a requester accepts an offer.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `offer_id` | `UUID` | `NOT NULL, UNIQUE, FK -> supplier_offers(id) ON DELETE RESTRICT` | One reservation per accepted offer |
| `request_id` | `UUID` | `NOT NULL, FK -> part_requests(id) ON DELETE RESTRICT` | |
| `inventory_id` | `UUID` | `NOT NULL, FK -> inventory(id) ON DELETE RESTRICT` | |
| `buyer_org_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE RESTRICT` | |
| `supplier_org_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE RESTRICT` | |
| `quantity_reserved` | `INTEGER` | `NOT NULL, CHECK (quantity_reserved > 0)` | |
| `total_price` | `NUMERIC(14, 2)` | `NOT NULL, CHECK (total_price >= 0)` | |
| `status` | `VARCHAR(20)` | `NOT NULL, DEFAULT 'ACTIVE', CHECK (status IN ('ACTIVE','COMPLETED','RELEASED','CANCELLED'))` | |
| `expires_at` | `TIMESTAMPTZ` | `NULL` | Optional reservation hold expiry |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_reservations_buyer` (`BTREE (buyer_org_id, status)`)
- `idx_reservations_supplier` (`BTREE (supplier_org_id, status)`)
- `idx_reservations_inventory` (`BTREE (inventory_id, status)`)

---

### 3.10 `transactions`
Immutable ledger of reservation and fulfillment state changes.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `reservation_id` | `UUID` | `NOT NULL, FK -> reservations(id) ON DELETE RESTRICT` | |
| `actor_user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE RESTRICT` | |
| `event_type` | `VARCHAR(40)` | `NOT NULL, CHECK (event_type IN ('RESERVATION_CREATED','STOCK_DISPATCHED','FULFILLMENT_COMPLETED','RESERVATION_RELEASED','RESERVATION_CANCELLED'))` | |
| `quantity_delta` | `INTEGER` | `NOT NULL` | e.g., `+3` reserved, `-3` released |
| `metadata` | `JSONB` | `NOT NULL, DEFAULT '{}'::jsonb` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_transactions_reservation` (`BTREE (reservation_id, created_at)`)

---

### 3.11 `verification_logs`
Audit trail of Network Admin actions on organization verification.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `organization_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `admin_user_id` | `UUID` | `NOT NULL, FK -> users(id) ON DELETE RESTRICT` | |
| `previous_status` | `VARCHAR(20)` | `NOT NULL` | |
| `new_status` | `VARCHAR(20)` | `NOT NULL` | |
| `reason` | `TEXT` | `NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_verification_logs_org` (`BTREE (organization_id, created_at DESC)`)

---

### 3.12 `notifications`
In-app notifications for procurement requests, offers, reservations, and verification updates.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `UUID` | `PK, DEFAULT gen_random_uuid()` | |
| `organization_id` | `UUID` | `NOT NULL, FK -> organizations(id) ON DELETE CASCADE` | |
| `user_id` | `UUID` | `NULL, FK -> users(id) ON DELETE CASCADE` | Null = org-wide notification |
| `notification_type` | `VARCHAR(40)` | `NOT NULL` | e.g., `NEW_PART_REQUEST`, `OFFER_RECEIVED`, `OFFER_ACCEPTED`, `ORG_VERIFIED` |
| `title` | `VARCHAR(200)` | `NOT NULL` | |
| `message` | `TEXT` | `NOT NULL` | |
| `reference_type` | `VARCHAR(40)` | `NULL` | e.g., `part_request`, `supplier_offer`, `reservation` |
| `reference_id` | `UUID` | `NULL` | |
| `is_read` | `BOOLEAN` | `NOT NULL, DEFAULT false` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL, DEFAULT now()` | |

**Indexes:**
- `idx_notifications_org_unread` (`BTREE (organization_id, is_read, created_at DESC)`)
