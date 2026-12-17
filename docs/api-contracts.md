# PartSync — REST API Contracts (`/api/v1`)

## 1. Conventions

- **Base URL:** `http://localhost:8000/api/v1`
- **Auth Header:** `Authorization: Bearer <access_token>` (JWT HS256)
- **Standard Error Envelope:**
  ```json
  {
    "error": {
      "code": "INSUFFICIENT_STOCK",
      "message": "Requested quantity (5) exceeds available unreserved stock (3).",
      "details": {}
    }
  }
  ```
- **Pagination Envelope:**
  ```json
  {
    "items": [],
    "total": 42,
    "page": 1,
    "page_size": 20
  }
  ```

---

## 2. Health & System

### `GET /health`
- **Purpose:** Liveness & PostgreSQL/PostGIS connectivity check.
- **Auth:** Public.
- **Response (`200 OK`):** `{"status": "ok", "database": "connected", "postgis": true}`
- **Errors:** `503 Service Unavailable` if DB unreachable.

---

## 3. Authentication Module (Dev 1)

### `POST /api/v1/auth/register`
- **Purpose:** Register a new organization and its initial `ORG_ADMIN` user. New organizations start with `verification_status = "PENDING"`.
- **Auth:** Public.
- **Request:**
  ```json
  {
    "organization": {
      "name": "Factory Alpha",
      "org_type": "FACTORY",
      "address": "Sector 4, MIHAN SEZ",
      "city": "Nagpur",
      "state": "Maharashtra",
      "country": "India",
      "postal_code": "441108",
      "latitude": 21.0583,
      "longitude": 79.0485,
      "contact_email": "ops@factoryalpha.example",
      "contact_phone": "+91-712-1111111"
    },
    "user": {
      "email": "aarav@factoryalpha.example",
      "password": "StrongPassword!123",
      "full_name": "Aarav Deshmukh"
    }
  }
  ```
- **Response (`201 Created`):** `{ "access_token": "jwt...", "token_type": "bearer", "user": UserProfile }`
- **Errors:** `409 Conflict` (`EMAIL_EXISTS`), `422 Unprocessable Entity` (validation).

### `POST /api/v1/auth/login`
- **Purpose:** Authenticate user and issue JWT.
- **Auth:** Public.
- **Request:** `{"email": "string", "password": "string"}`
- **Response (`200 OK`):** `{ "access_token": "jwt...", "token_type": "bearer", "user": UserProfile }`
- **Errors:** `401 Unauthorized` (`INVALID_CREDENTIALS`), `403 Forbidden` (`USER_INACTIVE`).

### `GET /api/v1/auth/me`
- **Purpose:** Fetch current authenticated user & organization profile.
- **Auth:** Authenticated (`ORG_USER`, `ORG_ADMIN`, `NETWORK_ADMIN`).
- **Response (`200 OK`):** `UserProfile`
- **Errors:** `401 Unauthorized`.

---

## 4. Organizations & Admin Verification Module (Dev 1)

### `POST /api/v1/organizations`
- **Purpose:** Register a new `factory`, `supplier`, or `repair_shop` organization (`verification_status` starts as `PENDING`). Publicly callable before user login is enabled.
- **Auth:** Public (`admin` type is rejected).
- **Request:**
  ```json
  {
    "name": "Factory Alpha",
    "org_type": "factory",
    "address": "Sector 4, MIHAN SEZ",
    "city": "Nagpur",
    "state": "Maharashtra",
    "country": "India",
    "postal_code": "441108",
    "latitude": 21.0583,
    "longitude": 79.0485,
    "contact_email": "ops@factoryalpha.example",
    "contact_phone": "+91-712-1111111",
    "is_synthetic": true
  }
  ```
- **Response (`201 Created`):** `OrganizationDetail`
- **Errors:** `409 Conflict` (`ORGANIZATION_EXISTS`), `422 Unprocessable Entity`.

### `GET /api/v1/organizations`
- **Purpose:** List organizations (filterable by `org_type`, `verification_status`, `city`).
- **Auth:** `NETWORK_ADMIN` sees all orgs (`OrganizationDetail`); other callers see `VERIFIED` orgs + their own org (`OrganizationPublic`).
- **Response (`200 OK`):** Paginated list of `OrganizationPublic` (or `OrganizationDetail` for `NETWORK_ADMIN`).
- **Errors:** `403 Forbidden` (`INSUFFICIENT_PERMISSIONS` if non-admin filters non-verified statuses).

### `GET /api/v1/organizations/{org_id}`
- **Purpose:** Get organization details. Owning org members and `NETWORK_ADMIN` receive private `OrganizationDetail` (`address`, `contact_email`, `contact_phone`); other callers receive `OrganizationPublic` only if `VERIFIED`.
- **Auth:** Public for `VERIFIED` (`OrganizationPublic`); owner/`NETWORK_ADMIN` for private `OrganizationDetail`.
- **Response (`200 OK`):** `OrganizationDetail` or `OrganizationPublic`
- **Errors:** `403 Forbidden` (`ORGANIZATION_NOT_VISIBLE`), `404 Not Found` (`ORGANIZATION_NOT_FOUND`).

### `PATCH /api/v1/organizations/me` and `PATCH /api/v1/organizations/{org_id}`
- **Purpose:** Update own organization's address, coordinates, or contact info.
- **Auth:** `ORG_ADMIN`.
- **Request:** Partial `OrganizationDetail` fields (`address`, `latitude`, `longitude`, `contact_phone`, etc.).
- **Response (`200 OK`):** `OrganizationDetail`
- **Errors:** `403 Forbidden`, `422 Unprocessable Entity`.

### `POST /api/v1/admin/organizations/{org_id}/verify`
- **Purpose:** Approve, reject, or suspend an organization and write a `verification_logs` entry + notification.
- **Auth:** `NETWORK_ADMIN` only.
- **Request:** `{"new_status": "VERIFIED" | "REJECTED" | "SUSPENDED", "reason": "string"}`
- **Response (`200 OK`):** `OrganizationDetail`
- **Errors:** `403 Forbidden`, `404 Not Found`, `400 Bad Request` (invalid status transition).

### `GET /api/v1/admin/organizations/{org_id}/verification-logs`
- **Purpose:** View verification audit history for an organization.
- **Auth:** `NETWORK_ADMIN` only.
- **Response (`200 OK`):** List of verification log entries.

---

## 5. Inventory Module (Dev 2)

### `GET /api/v1/inventory`
- **Purpose:** List inventory items for the caller's organization (supports `q`, `category`, `condition`, `in_stock_only`, pagination).
- **Auth:** Authenticated (`ORG_USER`, `ORG_ADMIN`).
- **Response (`200 OK`):** Paginated list of `InventoryItem`.

### `POST /api/v1/inventory`
- **Purpose:** Manually add an inventory item referencing an existing canonical `part_id` (requires `VERIFIED` organization).
- **Auth:** Authenticated (`ORG_USER`, `ORG_ADMIN` of `VERIFIED` org).
- **Request:**
  ```json
  {
    "part_id": "uuid",
    "original_part_number": "SKF 6205 2RS1",
    "original_name": "Deep groove ball bearing 25x52x15 rubber seal",
    "condition": "NEW",
    "available_quantity": 8,
    "reserved_quantity": 0,
    "unit_price": 395.00,
    "currency": "INR",
    "warehouse_location": "Aisle 3, Bin 12"
  }
  ```
- **Response (`201 Created`):** `InventoryItem`
- **Errors:** `403 Forbidden` (`ORG_NOT_VERIFIED`), `404 Not Found` (`PART_NOT_FOUND`), `409 Conflict` (`INVENTORY_DUPLICATE`), `422 Unprocessable Entity`.

### `POST /api/v1/inventory/{inventory_id}/verify`
- **Purpose:** Verify or flag stock freshness, update `last_verified_at` (and optionally `available_quantity`), and record a `VerificationLog` audit entry.
- **Auth:** Authenticated (owning org member/owner or `NETWORK_ADMIN`).
- **Request:** `{ "verification_status": "VERIFIED" | "FLAGGED" | "PENDING", "available_quantity": 7, "reason": "Physical bin count" }`
- **Response (`200 OK`):** `InventoryItem`
- **Errors:** `400 Bad Request` (`INVALID_QUANTITY`), `403 Forbidden`, `404 Not Found`.

### `PATCH /api/v1/inventory/{inventory_id}`
- **Purpose:** Update quantity, unit price, condition, warehouse location, or refresh `last_verified_at`.
- **Auth:** Authenticated (must belong to owning organization).
- **Request:** Partial update (`quantity_available`, `unit_price`, `warehouse_location`, `refresh_verification: true`).
- **Response (`200 OK`):** `InventoryItem`
- **Errors:** `403 Forbidden`, `404 Not Found`, `400 Bad Request` (`quantity_available < quantity_reserved`).

### `DELETE /api/v1/inventory/{inventory_id}`
- **Purpose:** Remove an inventory listing (only if `quantity_reserved == 0`).
- **Auth:** `ORG_ADMIN` of owning organization.
- **Response (`204 No Content`)**
- **Errors:** `409 Conflict` (`ACTIVE_RESERVATIONS_EXIST`).

---

## 6. Inventory Import & Normalization Module (Dev 2)

### `POST /api/v1/imports/upload`
- **Purpose:** Upload `.xlsx` or `.csv` file, parse with Pandas/OpenPyXL, normalize part identities, and upsert inventory.
- **Auth:** Authenticated (`ORG_USER`, `ORG_ADMIN` of `VERIFIED` org).
- **Request:** `multipart/form-data` with `file` and optional `column_mapping` JSON string.
- **Response (`201 Created`):** `InventoryImportJob`
- **Errors:** `400 Bad Request` (`UNSUPPORTED_FILE_TYPE`, `MISSING_REQUIRED_COLUMNS`), `413 Payload Too Large`.

### `GET /api/v1/imports`
- **Purpose:** List past inventory import jobs for caller's organization.
- **Auth:** Authenticated.
- **Response (`200 OK`):** Paginated list of `InventoryImportJob`.

### `GET /api/v1/imports/{import_id}`
- **Purpose:** Get detailed status and row-level error summary of an import job.
- **Auth:** Authenticated (owning org or `NETWORK_ADMIN`).
- **Response (`200 OK`):** `InventoryImportJob`

### `GET /api/v1/parts/{part_id}`
- **Purpose:** Get canonical part details, technical `specs`, and known `part_aliases`.
- **Auth:** Authenticated.
- **Response (`200 OK`):** `CanonicalPart`
- **Errors:** `404 Not Found`.

---

## 7. Hybrid Search, Geospatial & Compatibility Module (Dev 3)

### `GET /api/v1/search`
- **Purpose:** Hybrid search across network-wide verified inventory using exact part number, aliases, PostgreSQL FTS, `pg_trgm` fuzzy matching, attribute filters, and PostGIS distance ranking.
- **Auth:** Authenticated.
- **Query Params:**
  - `q` (string, required unless `part_id` given)
  - `category` (optional string)
  - `condition` (optional `PartCondition`)
  - `max_distance_km` (optional int, default `100`)
  - `in_stock_only` (bool, default `true`)
  - `include_alternatives` (bool, default `true`)
  - `specs` (optional JSON string, e.g. `{"bore_mm":25}`)
  - `sort_by` (`"relevance" | "distance" | "price" | "freshness"`, default `"relevance"`)
  - `page`, `page_size`
- **Response (`200 OK`):**
  ```json
  {
    "items": [ "SearchResultItem" ],
    "total": 3,
    "page": 1,
    "page_size": 20,
    "search_origin": { "latitude": 21.0583, "longitude": 79.0485 }
  }
  ```
- **Errors:** `400 Bad Request` (`MISSING_QUERY`), `422 Unprocessable Entity` (invalid `specs` JSON).

### `POST /api/v1/compatibility/compare`
- **Purpose:** Compare a target canonical part against one or more candidate parts spec-by-spec.
- **Auth:** Authenticated.
- **Request:** `{ "target_part_id": "uuid", "candidate_part_ids": ["uuid"] }`
- **Response (`200 OK`):** `{ "target_part": CanonicalPart, "assessments": { "<candidate_id>": CompatibilityAssessment } }`
- **Errors:** `404 Not Found`.

---

## 8. Procurement, Offers, Reservations & Notifications Module (Dev 4)

### `POST /api/v1/requests`
- **Purpose:** Create a procurement request and notify nearby verified organizations holding matching/alternative stock.
- **Auth:** Authenticated (`VERIFIED` org).
- **Request:**
  ```json
  {
    "part_id": "uuid-or-null",
    "requested_part_number": "6205-2RS",
    "requested_description": "Need 4 units of 6205-2RS bearing for Line 2 conveyor motor",
    "quantity_needed": 4,
    "urgency": "CRITICAL",
    "max_distance_km": 50,
    "allow_alternatives": false,
    "needed_by": "2026-12-18T12:00:00Z"
  }
  ```
- **Response (`201 Created`):** `PartRequestItem`
- **Errors:** `403 Forbidden` (`ORG_NOT_VERIFIED`), `422 Unprocessable Entity`.

### `GET /api/v1/requests`
- **Purpose:** List procurement requests (`scope=mine` for requests created by caller's org; `scope=network` for open requests visible to suppliers/factories).
- **Auth:** Authenticated.
- **Response (`200 OK`):** Paginated list of `PartRequestItem`.

### `GET /api/v1/requests/{request_id}`
- **Purpose:** Get request details and all submitted offers.
- **Auth:** Authenticated.
- **Response (`200 OK`):** `{ "request": PartRequestItem, "offers": [SupplierOfferItem] }`

### `POST /api/v1/requests/{request_id}/offers`
- **Purpose:** Submit a supplier offer against an open procurement request.
- **Auth:** Authenticated (`VERIFIED` org, cannot be the `requester_org_id`).
- **Request:**
  ```json
  {
    "inventory_id": "uuid",
    "offered_quantity": 3,
    "unit_price": 420.00,
    "lead_time_hours": 4,
    "is_alternative": false,
    "notes": "Available for immediate pickup from Hingna MIDC"
  }
  ```
- **Response (`201 Created`):** `SupplierOfferItem`
- **Errors:** `400 Bad Request` (`REQUEST_NOT_OPEN`, `OFFER_EXCEEDS_FREE_STOCK`), `403 Forbidden`.

### `POST /api/v1/offers/{offer_id}/accept`
- **Purpose:** Atomically accept an offer, lock inventory (`SELECT ... FOR UPDATE`), increment `quantity_reserved`, create `reservations` + `transactions` records, update `part_requests.quantity_fulfilled` and `status`, and send notifications.
- **Auth:** Authenticated (must belong to `requester_org_id`).
- **Response (`201 Created`):** `ReservationItem`
- **Errors:** `409 Conflict` (`INSUFFICIENT_STOCK`, `OFFER_ALREADY_PROCESSED`), `403 Forbidden`, `404 Not Found`.

### `GET /api/v1/reservations`
- **Purpose:** List reservations where caller's org is either `buyer_org_id` or `supplier_org_id`.
- **Auth:** Authenticated.
- **Response (`200 OK`):** Paginated list of `ReservationItem`.

### `POST /api/v1/reservations/{reservation_id}/complete`
- **Purpose:** Mark an active reservation as `COMPLETED` (deducts both `quantity_available` and `quantity_reserved`, writes `FULFILLMENT_COMPLETED` transaction).
- **Auth:** Authenticated (`buyer_org_id` or `supplier_org_id`).
- **Response (`200 OK`):** `ReservationItem`

### `POST /api/v1/reservations/{reservation_id}/release`
- **Purpose:** Cancel/release an `ACTIVE` reservation (decrements `quantity_reserved`, restores free stock, writes `RESERVATION_RELEASED` transaction).
- **Auth:** Authenticated (`buyer_org_id` or `supplier_org_id`).
- **Response (`200 OK`):** `ReservationItem`

### `GET /api/v1/notifications`
- **Purpose:** List notifications for caller's organization/user.
- **Auth:** Authenticated.
- **Response (`200 OK`):** Paginated list of notifications + `unread_count`.

### `PATCH /api/v1/notifications/{notification_id}/read`
- **Purpose:** Mark a notification as read.
- **Auth:** Authenticated.
- **Response (`200 OK`):** `{"id": "uuid", "is_read": true}`

---

## 9. Analytics Module (Dev 1)

### `GET /api/v1/analytics/overview`
- **Purpose:** Role-aware dashboard KPIs (inventory count, fresh stock %, open requests, active reservations; for `NETWORK_ADMIN`, includes pending verifications and network-wide totals).
- **Auth:** Authenticated.
- **Response (`200 OK`):**
  ```json
  {
    "total_inventory_skus": 124,
    "total_units_available": 1480,
    "fresh_stock_percentage": 91.5,
    "open_requests": 4,
    "active_reservations": 2,
    "pending_verifications": 1,
    "category_breakdown": [
      { "category": "Bearings", "sku_count": 48, "total_units": 620 }
    ]
  }
  ```
