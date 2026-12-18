# PartSync — Phase 7: Logistics, Order Fulfilment, Delivery Tracking & Transaction Reliability Architecture

**Checkpoint:** 7.1 (Architecture Audit & Design Baseline)  
**Branch:** `phase-7` (stacked on `phase-6` commit `0536e7f`, targeting `PR #6`)

---

## 1. Existing Architecture Audit (Phases 1–6)

### 1.1 Purchase Orders (`app.modules.procurement_network.models.PurchaseOrder`)
- Currently stored in `purchase_orders` with single-line item fields (`part_id`, `part_number_snapshot`, `part_name_snapshot`, `quantity`, `unit`, `unit_price`, `total_amount`, `currency`, `condition`), basic shipping fields (`carrier_name`, `shipping_reference`, `expected_delivery_date`), and lifecycle statuses:
  - `DRAFT -> SUBMITTED -> ACKNOWLEDGED -> PROCESSING -> SHIPPED -> DELIVERED -> COMPLETED`
  - Terminal cancellation/rejection states: `CANCELLED`, `REJECTED`.
- Eligibility for supplier fulfilment: a `PurchaseOrder` becomes eligible when owned by `supplier_organization_id` and in `ACKNOWLEDGED`, `PROCESSING`, or `SHIPPED` (partial shipments continuing fulfilment) — and not `DRAFT`, `SUBMITTED`, `CANCELLED`, `REJECTED`, or `COMPLETED`.

### 1.2 Inventory & Stock Reservations (`Inventory`, `Reservation`, `Transaction`)
- `Inventory` (`inventory` table) stores:
  - `available_quantity >= 0`
  - `reserved_quantity >= 0`
  - `CheckConstraint("reserved_quantity <= available_quantity")`
  - Computed property `free_quantity = max(0, available_quantity - reserved_quantity)`.
- Phase 2 `procurement` introduced `PartRequest` / `SupplierOffer` / `Reservation` / `Transaction` for quick single-offer reservations, whereas Phase 6 introduced structured `RFQ` -> `Quotation` -> `PurchaseOrder`. Phase 6 deliberately left inventory undeducted during RFQ/quotation/PO creation so stock allocation happens cleanly during controlled fulfilment.

### 1.3 Audit Events & Notifications
- `ProcurementEvent` (`procurement_events` table) provides an immutable append-only audit stream keyed by `(entity_type, entity_id, created_at)`.
- `Notification` (`notifications` table) powers organization-scoped in-app notifications (`app/modules/notifications/service.py`) integrated with the frontend notification bell (`app-shell.tsx`).

### 1.4 Identified Gaps for Phase 7
1. **No Normalized Line Items (`purchase_order_items`):** Single `PurchaseOrder` columns cannot independently track ordered, reserved, shipped, delivered, cancelled, returned, and backordered quantities per item across multiple partial shipments.
2. **No Multi-Shipment Entities:** One `PurchaseOrder` currently holds only one scalar `shipping_reference`/`carrier_name`, preventing partial shipments, multi-carrier tracking, and independent shipment lifecycles.
3. **No Shipment Tracking, Milestones, Proof of Delivery, or Exceptions:** Status transitions and delivery exceptions (`DELAYED`, `DELIVERY_FAILED`, `LOST`, `DAMAGED`, `RETURNED`) have no dedicated models, carrier adapter abstraction, or structured POD metadata.
4. **No Inventory Fulfilment Reconciliation Ledger:** There is no atomic `FOR UPDATE` stock reservation/dispatch/return reconciliation linked to `PurchaseOrderItem` and `ShipmentItem` with idempotent movement records preventing double deductions.

---

## 2. Proposed Phase 7 Logistics Architecture

### 2.1 Database Models & Relationships
1. **`PurchaseOrderItem` (`purchase_order_items`)**
   - Normalizes line items for every `PurchaseOrder` (`line_number`, `part_id`, `source_inventory_id`, snapshots, `ordered_quantity`, `allocated_quantity`, `shipped_quantity`, `delivered_quantity`, `cancelled_quantity`, `returned_quantity`, `unit`, `unit_price`, `condition`).
   - Existing `PurchaseOrder` rows are automatically hydrated/backfilled with a `line_number=1` `PurchaseOrderItem`, and Phase 6 `po_service.create_purchase_order` writes a `PurchaseOrderItem` automatically so all Phase 6 callers stay 100% compatible.
   - `PurchaseOrder` adds `fulfilment_status` (`UNFULFILLED`, `PARTIALLY_FULFILLED`, `FULFILLED`, `CANCELLED`).

2. **`Shipment` (`shipments`)**
   - Unique `shipment_number` (`SHP-YYYYMMDD-XXXXXX`), `purchase_order_id`, `supplier_organization_id`, `buyer_organization_id`, `created_by_user_id`.
   - Internal `tracking_number` (`PS-TRK-...`), optional `carrier_name`, `carrier_code`, `carrier_tracking_number`, `carrier_metadata` JSON.
   - `status` (`CREATED`, `READY_FOR_DISPATCH`, `DISPATCHED`, `PICKED_UP`, `IN_TRANSIT`, `OUT_FOR_DELIVERY`, `DELIVERED`, `DELIVERY_FAILED`, `DELAYED`, `CANCELLED`, `LOST`, `RETURNED`).
   - Origin/destination summaries (respecting coordinate/address privacy rules), `dispatched_at`, `estimated_delivery_date`, `actual_delivery_date`, `idempotency_key`.

3. **`ShipmentItem` (`shipment_items`)**
   - `shipment_id`, `purchase_order_item_id`, `part_id`, `shipped_quantity > 0`, `delivered_quantity >= 0`, `unit`.

4. **`ShipmentTrackingEvent` (`shipment_tracking_events`) & `ShipmentMilestone` (`shipment_milestones`)**
   - Immutable chronological tracking events (`event_type`, `status`, `milestone_code`, `description`, `location_text`, `event_timestamp`, `source`, `raw_payload`, `idempotency_key`).
   - Normalized `ShipmentMilestone` progress tracker (`CREATED`, `READY_FOR_DISPATCH`, `DISPATCHED`, `PICKED_UP`, `IN_TRANSIT`, `OUT_FOR_DELIVERY`, `DELIVERY_ATTEMPTED`, `DELIVERED`, `EXCEPTION`, `RETURNED`).

5. **`DeliveryConfirmation` (`delivery_confirmations`)**
   - Strict Proof-of-Delivery (POD) record (`shipment_id`, `confirmed_by_user_id`, `confirmed_by_org_id`, `recipient_name`, `confirmed_at`, `delivery_notes`, `proof_reference`, `proof_storage_key`, `confirmation_source`, `verified_condition`).
   - Never exposes private internal filesystem/object keys to unauthorized callers; ordinary tracking updates (`DELIVERED` carrier event) are tracked separately from verified recipient POD confirmation unless explicitly confirmed.

6. **`DeliveryException` (`delivery_exceptions`)**
   - Structured exception records (`exception_type`: `DELAYED`, `FAILED_ATTEMPT`, `DAMAGED`, `LOST`, `INCORRECT_ADDRESS`, `CANCELLED`, `RETURNED`, `OTHER`), `severity`, `description`, `reported_by_org_id`, `reported_by_user_id`, `status` (`OPEN`, `INVESTIGATING`, `RESOLVED`, `CLOSED`), `resolution_notes`, `resolved_at`.

7. **`InventoryFulfilmentMovement` (`inventory_fulfilment_movements`)**
   - Immutable idempotent stock ledger linking `inventory_id`, `purchase_order_item_id`, `shipment_item_id`, `movement_type` (`RESERVE_FOR_SHIPMENT`, `STOCK_DISPATCHED`, `RELEASE_RESERVATION`, `RETURN_RESTOCK_VERIFIED`), `quantity_delta`, `before_available`, `after_available`, `before_reserved`, `after_reserved`, with unique `(shipment_item_id, movement_type)` constraint guaranteeing zero double deductions.

### 2.2 Carrier Tracking Abstraction
- `CarrierTrackingAdapter` protocol/ABC with standardized `StandardTrackingEvent` DTO and `InternalCarrierAdapter` default implementation (works offline without paid external credentials or fabricated courier telemetry).
- Extensible registry `get_carrier_adapter(carrier_code)` allowing future external carrier adapters without modifying `shipment_service`.

### 2.3 Inventory Consistency & Fulfilment Rules
1. Creating a quotation or Purchase Order **never** deducts `Inventory.available_quantity` and **never** reserves stock prematurely.
2. When creating a `Shipment` referencing a `PurchaseOrderItem` with `source_inventory_id`:
   - Lock `Inventory` row via `SELECT ... FOR UPDATE` (PostgreSQL row lock; atomic transaction on SQLite).
   - Verify `free_quantity >= shipped_quantity` AND `po_item.outstanding_allocatable >= shipped_quantity`.
   - Increment `Inventory.reserved_quantity += shipped_quantity` and append idempotent `RESERVE_FOR_SHIPMENT`.
3. When transitioning a `Shipment` to `DISPATCHED`:
   - Deduct both `available_quantity -= shipped_quantity` and `reserved_quantity -= shipped_quantity` atomically, recording `STOCK_DISPATCHED` once per `shipment_item_id`.
4. When cancelling before dispatch (`CREATED`, `READY_FOR_DISPATCH`):
   - Release `Inventory.reserved_quantity -= shipped_quantity` ONLY when explicit reservation exists and no dispatch movement occurred (`RELEASE_RESERVATION`).
5. When cancelling/returning **after** dispatch:
   - Never silently restore `available_quantity`. Restocking requires explicit physical return inspection (`confirm_physical_return=True`) creating `RETURN_RESTOCK_VERIFIED`.

### 2.4 Security & Access Control
- All `/api/v1/shipments*` and `/api/v1/logistics/*` endpoints require JWT authentication (`get_current_user`).
- Organization isolation derived strictly from `CallerContext`:
  - Only `supplier_organization_id` users may create shipments, dispatch, report carrier updates, or update pre-delivery fulfilment.
  - Both `buyer_organization_id` and `supplier_organization_id` may view their shared shipments, timelines, and report delivery exceptions.
  - `buyer_organization_id` (or `NETWORK_ADMIN`) records buyer Proof-of-Delivery receipt confirmations; third-party organizations receive `403`.
