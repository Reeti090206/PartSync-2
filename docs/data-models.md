# PartSync — Shared Data Models

This document defines the canonical data structures shared between the FastAPI backend (Pydantic v2 schemas) and the Next.js frontend (TypeScript interfaces).

---

## 1. Enumerations

```text
OrgType:             "FACTORY" | "SUPPLIER" | "REPAIR_SHOP" | "ADMIN"
VerificationStatus:  "PENDING" | "VERIFIED" | "REJECTED" | "SUSPENDED"
UserRole:            "ORG_USER" | "ORG_ADMIN" | "NETWORK_ADMIN"
PartCondition:       "NEW" | "REFURBISHED" | "SURPLUS_UNUSED" | "USED_TESTED"
ImportStatus:        "PROCESSING" | "COMPLETED" | "COMPLETED_WITH_ERRORS" | "FAILED"
CompatibilityTier:   "EXACT_MATCH" | "POTENTIAL_ALTERNATIVE" | "RELATED_COMPONENT" | "INCOMPATIBLE"
RequestUrgency:      "LOW" | "MEDIUM" | "HIGH" | "CRITICAL"
RequestStatus:       "OPEN" | "PARTIALLY_FULFILLED" | "FULFILLED" | "CANCELLED" | "EXPIRED"
OfferStatus:         "PENDING" | "ACCEPTED" | "REJECTED" | "WITHDRAWN"
ReservationStatus:   "ACTIVE" | "COMPLETED" | "RELEASED" | "CANCELLED"
```

---

## 2. Organizations & Users

### `OrganizationSummary`
```json
{
  "id": "uuid",
  "name": "Factory Beta",
  "org_type": "FACTORY",
  "verification_status": "VERIFIED",
  "city": "Nagpur",
  "state": "Maharashtra",
  "latitude": 21.1165,
  "longitude": 78.9901,
  "is_synthetic": true
}
```

### `OrganizationDetail` (extends `OrganizationSummary`)
```json
{
  "address": "Plot C-14, Hingna MIDC",
  "country": "India",
  "postal_code": "440016",
  "contact_email": "stores@factorybeta.example",
  "contact_phone": "+91-712-0000000",
  "created_at": "2026-12-17T10:00:00Z",
  "updated_at": "2026-12-17T10:00:00Z"
}
```

### `UserProfile`
```json
{
  "id": "uuid",
  "organization_id": "uuid",
  "email": "procurement@factoryalpha.example",
  "full_name": "Aarav Deshmukh",
  "role": "ORG_ADMIN",
  "is_active": true,
  "organization": { "OrganizationSummary" }
}
```

---

## 3. Canonical Parts & Aliases

### `CanonicalPart`
```json
{
  "id": "uuid",
  "canonical_part_number": "6205-2RS",
  "name": "Deep Groove Ball Bearing 6205-2RS",
  "category": "Bearings",
  "manufacturer": "SKF",
  "description": "Single row deep groove ball bearing, 25x52x15 mm, double rubber seal",
  "specs": {
    "bore_mm": 25,
    "od_mm": 52,
    "width_mm": 15,
    "seal_type": "2RS",
    "bearing_type": "Deep Groove Ball"
  },
  "aliases": ["6205 2RS", "6205-2RS1", "6205 DDU"],
  "is_synthetic": true,
  "created_at": "2026-12-17T10:00:00Z"
}
```

---

## 4. Inventory & Imports

### `InventoryItem`
```json
{
  "id": "uuid",
  "organization_id": "uuid",
  "part_id": "uuid",
  "canonical_part_number": "6205-2RS",
  "part_name": "Deep Groove Ball Bearing 6205-2RS",
  "category": "Bearings",
  "original_part_number": "SKF 6205 2RS1",
  "original_description": "Ball Bearing 25mm ID Rubber Sealed",
  "condition": "NEW",
  "quantity_available": 3,
  "quantity_reserved": 0,
  "quantity_free": 3,
  "unit_price": 420.00,
  "currency": "INR",
  "warehouse_location": "Rack B-04",
  "last_verified_at": "2026-12-17T08:30:00Z",
  "is_synthetic": true
}
```

### `InventoryImportJob`
```json
{
  "id": "uuid",
  "file_name": "hingna_spares_dec.xlsx",
  "file_type": "XLSX",
  "status": "COMPLETED_WITH_ERRORS",
  "total_rows": 45,
  "imported_rows": 43,
  "new_parts_created": 6,
  "failed_rows": 2,
  "error_summary": [
    { "row": 12, "reason": "quantity_available must be >= 0" },
    { "row": 31, "reason": "Missing original_description" }
  ],
  "created_at": "2026-12-17T09:00:00Z",
  "completed_at": "2026-12-17T09:00:03Z"
}
```

---

## 5. Search & Compatibility Results

### `CompatibilityAssessment`
```json
{
  "tier": "POTENTIAL_ALTERNATIVE",
  "requires_engineering_validation": true,
  "summary": "Dimensions match (25x52x15 mm), but seal_type differs (ZZ metal shield vs 2RS rubber seal).",
  "matching_attributes": [
    { "attribute": "bore_mm", "target_value": 25, "candidate_value": 25 },
    { "attribute": "od_mm", "target_value": 52, "candidate_value": 52 },
    { "attribute": "width_mm", "target_value": 15, "candidate_value": 15 }
  ],
  "conflicting_attributes": [
    { "attribute": "seal_type", "target_value": "2RS", "candidate_value": "ZZ", "severity": "WARNING" }
  ],
  "missing_attributes": []
}
```

### `SearchResultItem`
Combines canonical part, organization stock, geospatial distance, freshness, and compatibility:
```json
{
  "inventory_id": "uuid",
  "part": { "CanonicalPart" },
  "organization": { "OrganizationSummary" },
  "original_description": "6205-2RS1 Deep Groove Bearing",
  "condition": "NEW",
  "quantity_free": 8,
  "unit_price": 395.00,
  "currency": "INR",
  "distance_km": 18.4,
  "last_verified_at": "2026-12-16T14:00:00Z",
  "freshness_hours": 28,
  "relevance_score": 0.94,
  "composite_rank_score": 0.91,
  "compatibility": { "CompatibilityAssessment" }
}
```

---

## 6. Procurement, Offers & Reservations

### `PartRequestItem`
```json
{
  "id": "uuid",
  "requester_org": { "OrganizationSummary" },
  "part_id": "uuid",
  "requested_part_number": "6205-2RS",
  "requested_description": "Need 4 units of 6205-2RS bearing for Line 2 conveyor motor",
  "quantity_needed": 4,
  "quantity_fulfilled": 0,
  "urgency": "CRITICAL",
  "max_distance_km": 50,
  "allow_alternatives": false,
  "status": "OPEN",
  "needed_by": "2026-12-18T12:00:00Z",
  "offer_count": 2,
  "created_at": "2026-12-17T11:00:00Z"
}
```

### `SupplierOfferItem`
```json
{
  "id": "uuid",
  "request_id": "uuid",
  "supplier_org": { "OrganizationSummary" },
  "inventory_id": "uuid",
  "offered_quantity": 3,
  "unit_price": 420.00,
  "currency": "INR",
  "lead_time_hours": 4,
  "is_alternative": false,
  "distance_km": 12.6,
  "notes": "Available for immediate pickup from Hingna MIDC store",
  "status": "PENDING",
  "created_at": "2026-12-17T11:15:00Z"
}
```

### `ReservationItem`
```json
{
  "id": "uuid",
  "offer_id": "uuid",
  "request_id": "uuid",
  "inventory_id": "uuid",
  "buyer_org": { "OrganizationSummary" },
  "supplier_org": { "OrganizationSummary" },
  "canonical_part_number": "6205-2RS",
  "quantity_reserved": 3,
  "total_price": 1260.00,
  "currency": "INR",
  "status": "ACTIVE",
  "expires_at": "2026-12-19T11:20:00Z",
  "created_at": "2026-12-17T11:20:00Z"
}
```
