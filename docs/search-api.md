# PartSync — Search & Compatibility API Documentation

**Router:** `backend/app/modules/search/router.py`  
**Scope:** Checkpoint 4.8 — Authenticated REST endpoints exposing PartSync's exact matching, FTS/fuzzy discovery, technical compatibility classification, and explainable ranking.

All search routes are mounted under both `/api/search/*` and `/api/v1/search/*` and require a valid `Authorization: Bearer <jwt>` token (`get_current_user`). Organization visibility context is derived strictly from the JWT (`current_user.organization_id`); client-supplied `organization_id` fields are rejected (`422`). Cross-organization listings strictly require `Organization.verification_status == VERIFIED` and `Inventory.verification_status == VERIFIED`, returning `OrganizationPublic` metadata only (no addresses, emails, warehouse racks, or import IDs).

---

## 1. Endpoints

| Method | Paths | Purpose |
|---|---|---|
| `POST` | `/api/search/parts`, `/api/v1/search/parts` | Hybrid search with filters, optional `target_part_id` or `target_specs`, pagination, and explainable ranking. |
| `GET` | `/api/search/parts`, `/api/v1/search/parts` | Query-parameter interface to hybrid search (`q`, `manufacturer`, `category`, `in_stock_only`, `exclude_incompatible`, `target_part_id`, `page`, `page_size`). |
| `GET` | `/api/search/exact`, `/api/v1/search/exact` | Authoritative exact canonical, registered alias, and manufacturer-qualified identifier lookup (`part_number`, `manufacturer`, `in_stock_only`). |
| `POST` | `/api/search/compare`, `/api/v1/search/compare` | Spec-by-spec compatibility comparison for `target_part_id` against `1..25` `candidate_part_ids`. |

---

## 2. Parameters & Validation Limits

- `query` / `q`: optional string (`max_length = 300`). Empty/whitespace queries return `200 OK` with `total = 0` and `items = []`.
- `part_number` (on `/exact`): required string (`min_length = 1`, `max_length = 120`).
- `manufacturer`: optional string (`max_length = 120`), normalized via `normalize_manufacturer()`.
- `category`: optional string (`max_length = 100`).
- `in_stock_only`: boolean (`false` default on `/parts` to include out-of-stock canonical matches; `true` excludes parts with `total_free_quantity == 0`. `true` default on `/exact` for returned `inventory_listings`).
- `exclude_incompatible`: boolean (`false` default; `true` drops `INCOMPATIBLE` results).
- `target_part_id` / `target_specs`: optional exclusive comparison target (`422` if both provided; `404` `TARGET_PART_NOT_FOUND` if UUID does not exist; `target_specs` supports up to 30 non-negative scalar specs).
- `page`: integer `1..1000` (default `1`). `page_size`: integer `1..100` (default `20`).

---

## 3. Response Semantics & Errors

- **Match Tiers:** `CANONICAL_PART_NUMBER` > `REGISTERED_ALIAS` > `MANUFACTURER_QUALIFIED` > `FULL_TEXT` > `FUZZY`. Exact ambiguous matches report `match_type = "AMBIGUOUS"` (`is_ambiguous = true`).
- **Compatibility:** `EXACT`, `POTENTIAL_ALTERNATIVE` (`requires_engineering_validation = true`), `RELATED`, `INCOMPATIBLE` (`is_valid_alternative = false`, always demoted below valid candidates).
- **Explainability & Non-Probability:** Each `PartSearchItem` includes `ranking_explanation` (`is_probability = false`, `signals`, `matching_signals`, `negative_signals`, `missing_specifications`, `ranking_reasons`) and separated `dimensions` (`distance_km = null`, `delivery_estimate = null` — never fabricated).
- **Errors:**
  - `401 Unauthorized` (`AUTHENTICATION_REQUIRED` / `INVALID_TOKEN`) when missing or invalid Bearer token.
  - `403 Forbidden` (`USER_INACTIVE`) for deactivated accounts.
  - `404 Not Found` (`TARGET_PART_NOT_FOUND` / `CANDIDATE_PART_NOT_FOUND`) when specified UUIDs do not exist.
  - `422 Unprocessable Entity` for invalid pagination limits, negative specs, conflicting targets, or unexpected JSON fields.

---

## 4. Example Request (`POST /api/v1/search/parts`)

```json
{
  "query": "ball bearing",
  "category": "Bearings",
  "target_specs": {
    "bore_mm": 25,
    "od_mm": 52,
    "width_mm": 15,
    "seal_type": "2RS"
  },
  "exclude_incompatible": true,
  "page": 1,
  "page_size": 20
}
```
