# Phase 7 — Logistics, Order Fulfilment, Delivery Tracking & Transaction Reliability

## Overview

Phase 7 extends PartSync's B2B procurement network with full post-PO execution:

- **Partial & Multi-Shipment Fulfilment** across normalized Purchase Order line items (`PurchaseOrderItem`) and backorder cancellation.
- **Inventory Stock Reconciliation** with row-level `SELECT ... FOR UPDATE` locking (PostgreSQL), non-negative guards, zero double-deduction, and append-only audit ledger (`InventoryFulfilmentMovement`).
- **Carrier Tracking Abstraction** (`InternalCarrierAdapter`, `ManualExternalCarrierAdapter`) with pluggable adapter registry (`GET /api/v1/logistics/carriers`).
- **Controlled Shipment Lifecycle** enforcing a 12-state finite state machine, idempotency-key deduplication, automatic PO synchronization, and terminal state immutability.
- **Milestones & Proof of Delivery (POD)** enforcing buyer-only confirmation, recipient validation, and sanitized storage-key metadata (`has_proof_document: bool`).
- **Delivery Exceptions** for delays, damaged parcels, short counts, wrong parts, lost shipments, failed attempts, cancellations, and verified returns.
- **Organization-Scoped Logistics Notifications** with per-milestone duplicate prevention.
- **Frontend Buyer & Supplier Logistics Dashboards** at `/shipments`, `/shipments/[id]`, and integrated Purchase Order fulfilment summaries in `/orders/[id]`.

---

## Database Schema & Alembic Migration

- Migration: `backend/alembic/versions/7a2001a1b2c3_add_logistics_and_fulfilment_tables.py` (`down_revision = '6e9004a1b2c3'`).
- New & extended tables:
  - `purchase_orders.fulfilment_status` (`FulfilmentStatus` enum)
  - `purchase_order_items` (`ordered_quantity`, `allocated_quantity`, `shipped_quantity`, `delivered_quantity`, `cancelled_quantity`, `returned_quantity`, unique `(purchase_order_id, line_number)`)
  - `shipments` (supplier & buyer org references, `ShipmentStatus`, carrier metadata, origin/destination summaries, unique `(supplier_organization_id, idempotency_key)`)
  - `shipment_items` (links `shipment_id` + `purchase_order_item_id` + `source_inventory_id`)
  - `shipment_tracking_events` (chronological carrier/manual events with optional unique `idempotency_key`)
  - `shipment_milestones` (`ShipmentMilestoneCode` milestones)
  - `delivery_confirmations` (unique `shipment_id`, buyer POD with optional `proof_storage_key` kept private)
  - `delivery_exceptions` (`DeliveryExceptionType`, severity, `DeliveryExceptionStatus`)
  - `inventory_fulfilment_movements` (`RESERVE_FOR_SHIPMENT`, `STOCK_DISPATCHED`, `RELEASE_RESERVATION`, `RETURN_RESTOCK_VERIFIED` with `before_*` / `after_*` snapshots)

---

## Inventory Reconciliation Rules

All stock changes run inside atomic transactions:

1. **Create Shipment (`CREATED`)**: Keeps physical `available_quantity` intact while incrementing `reserved_quantity` by `shipped_quantity` (`RESERVE_FOR_SHIPMENT`), verifying `free_quantity >= shipped_quantity` (`available_quantity - reserved_quantity`).
2. **Dispatch (`DISPATCHED`)**: Decrements both `available_quantity` and `reserved_quantity` atomically by `shipped_quantity` (`STOCK_DISPATCHED`). `dispatch_immediately=True` executes reservation followed immediately by dispatch in one atomic transaction without double deduction.
3. **Pre-Dispatch Cancellation (`CANCELLED` from `CREATED` / `READY_FOR_DISPATCH`)**: Decrements `reserved_quantity` without changing `available_quantity`, restoring free stock cleanly (`RELEASE_RESERVATION`).
4. **Post-Dispatch Cancellation / Return (`CANCELLED` / `RETURNED`)**: Physical stock is **not** automatically restored unless `confirm_physical_return=True` is explicitly provided (`RETURN_RESTOCK_VERIFIED`).

---

## API Endpoints (`/api/v1`)

| Method | Path | Access | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/logistics/carriers` | Authenticated | List registered carrier tracking adapters |
| `GET` | `/logistics/eligible-purchase-orders` | Supplier / Admin | List POs eligible for shipment creation with unallocated balance |
| `GET` | `/purchase-orders/{po_id}/fulfilment` | Buyer / Supplier / Admin | Retrieve PO fulfilment breakdown, backorders & shipments |
| `POST` | `/purchase-orders/{po_id}/cancel-backorder` | Buyer / Supplier / Admin | Explicitly cancel remaining unshipped/backordered quantity |
| `POST` | `/shipments` | Supplier / Admin | Create (and optionally dispatch) shipment against an eligible PO |
| `GET` | `/shipments` | Authenticated | List org-scoped shipments with `role_view`, `status`, `purchase_order_id`, `q` filters |
| `GET` | `/shipments/{shipment_id}` | Buyer / Supplier / Admin | Retrieve complete shipment details, milestones, POD & exceptions |
| `POST` | `/shipments/{shipment_id}/dispatch` | Supplier / Admin | Dispatch `CREATED` / `READY_FOR_DISPATCH` shipment |
| `POST` | `/shipments/{shipment_id}/tracking-events` | Supplier / Admin | Append manual carrier tracking checkpoint |
| `POST` | `/shipments/{shipment_id}/status` | Role-enforced | Execute controlled status transition |
| `GET` | `/shipments/{shipment_id}/milestones` | Buyer / Supplier / Admin | List normalized milestones |
| `POST` | `/shipments/{shipment_id}/confirm-delivery` | Buyer / Admin | Record auditable Proof of Delivery |
| `GET` | `/shipments/{shipment_id}/delivery-confirmation` | Buyer / Supplier / Admin | Retrieve sanitized POD summary |
| `POST` | `/shipments/{shipment_id}/exceptions` | Buyer / Supplier / Admin | Report delivery exception (buyers blocked from `CANCELLED`) |
| `GET` | `/shipments/{shipment_id}/exceptions` | Buyer / Supplier / Admin | List exceptions on shipment |
| `POST` | `/shipments/{shipment_id}/exceptions/{exception_id}/resolve` | Buyer / Supplier / Admin | Update exception resolution status & audit notes |
| `GET` | `/shipments/{shipment_id}/inventory-movements` | Supplier / Admin | View shipment stock reconciliation ledger |
| `GET` | `/logistics/inventory/{inventory_id}/movements` | Supplier Owner / Admin | View item-level fulfilment stock ledger |

---

## Frontend Logistics Workspace

- **`/shipments`**: Role-aware buyer incoming & supplier outgoing shipments table, status filter, tracking/PO search, pagination, and Supplier "Create Shipment" dialog prefilled from eligible Purchase Orders.
- **`/shipments/[id]`**: Milestone strip, line items, PO partial fulfilment progress, Supplier dispatch/status/tracking-event controls, Buyer POD confirmation panel, Exception reporting/resolution panel, Tracking timeline, and Supplier-only Stock Reconciliation Ledger.
- **`/orders/[id]`**: Integrated Fulfilment & Shipments progress card with direct links to shipments and explicit backorder cancellation.
- **Notification Bell (`app-shell.tsx`)**: Clicking `SHIPMENT` notifications marks read and routes directly to `/shipments/[id]`.

---

## Validation Scope & Limitations

- SQLite in-memory automated tests validate HTTP contracts, authorization rules, state transitions, stock arithmetic, partial fulfilment, POD, exceptions, notifications, and end-to-end flows.
- SQLite does **not** enforce PostgreSQL `SELECT ... FOR UPDATE` row locking semantics, PostgreSQL enum DDL constraints, or live PostGIS spatial queries; those require a live PostgreSQL + PostGIS instance.
- No live external carrier API webhooks or courier API credentials are configured in Phase 7; external carriers operate in manual tracking entry mode (`ManualExternalCarrierAdapter`).
