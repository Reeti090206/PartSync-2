# PartSync — Phase 7 Carrier & Tracking Integration Contract

**Checkpoint:** 7.4 (`app/modules/logistics/carriers.py`)

---

## 1. Design Principles

- **Zero Fabricated Telemetry:** Without configured courier API credentials, adapters run strictly in manual tracking mode (`supports_live_api = False`) and never simulate carrier GPS coordinates or webhook feeds.
- **Carrier-Agnostic Event Normalization:** All tracking updates pass through `CarrierTrackingAdapter.normalize_manual_update(...)` returning a `StandardTrackingEvent`:
  - `event_type` (string)
  - `status` (`ShipmentStatus`)
  - `milestone_code` (`ShipmentMilestoneCode`)
  - `description` (string)
  - `location_text` (optional human-readable hub/city)
  - `source` (`SUPPLIER_MANUAL` or `CARRIER_MANUAL:<CODE>`)
  - `event_timestamp` (UTC `datetime`)
  - `raw_payload` (validated scalar JSON metadata)

---

## 2. Internal & External Tracking Numbers

- Every `Shipment` automatically receives a unique internal PartSync tracking identifier: `PS-TRK-YYYYMMDD-<8-HEX>`.
- Suppliers may optionally specify `carrier_code`, `carrier_name`, `carrier_tracking_number` (validated against `^[A-Za-z0-9][A-Za-z0-9._/-]{2,119}$`), and scalar `carrier_metadata` (max 25 keys).

---

## 3. Adding Future External Carrier APIs

1. Subclass `CarrierTrackingAdapter` and set `supports_live_api = True`.
2. Implement `fetch_remote_tracking(tracking_number)` reading credentials strictly from environment variables (never hardcoded or logged).
3. Register the adapter at application startup using `register_carrier_adapter(...)`.
4. Existing `shipment_service` and frontend tracking timelines require **zero** schema or endpoint rewrites.
