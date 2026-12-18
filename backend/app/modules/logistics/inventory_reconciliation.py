"""Atomic inventory reservation & fulfilment reconciliation ledger helpers."""

from __future__ import annotations

from typing import List, Optional
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.db.enums import InventoryMovementType, UserRole
from app.modules.inventory.models import Inventory
from app.modules.logistics.models import InventoryFulfilmentMovement, Shipment, ShipmentItem
from app.modules.logistics.schemas import InventoryMovementResponse
from app.modules.organizations.dependencies import CallerContext
from app.modules.procurement_network.models import PurchaseOrderItem
from app.modules.suppliers.geo import is_postgresql_session


def build_lock_inventory_statement(inventory_id: UUID, *, for_update: bool = True):
    """Build SQLAlchemy select statement with optional PostgreSQL row-level FOR UPDATE lock."""
    stmt = select(Inventory).where(Inventory.id == inventory_id)
    if for_update:
        stmt = stmt.with_for_update()
    return stmt


def _lock_inventory_row(db: Session, inventory_id: UUID) -> Inventory:
    """Acquire row-level lock on Inventory under PostgreSQL, or atomic transaction read on SQLite."""
    stmt = build_lock_inventory_statement(inventory_id, for_update=is_postgresql_session(db))
    inv = db.execute(stmt).scalar_one_or_none()
    if inv is None:
        raise AppException(
            status.HTTP_404_NOT_FOUND,
            "SOURCE_INVENTORY_NOT_FOUND",
            f"Linked source inventory '{inventory_id}' was not found.",
        )
    return inv


def _has_movement(db: Session, shipment_item_id: UUID, movement_type: InventoryMovementType) -> bool:
    return (
        db.execute(
            select(InventoryFulfilmentMovement.id).where(
                InventoryFulfilmentMovement.shipment_item_id == shipment_item_id,
                InventoryFulfilmentMovement.movement_type == movement_type,
            )
        ).first()
        is not None
    )


def reserve_stock_for_shipment_item(
    db: Session,
    *,
    po_item: PurchaseOrderItem,
    ship_item: ShipmentItem,
    actor_user_id: Optional[UUID],
) -> Optional[InventoryFulfilmentMovement]:
    """Reserve free inventory when a ShipmentItem allocates stock prior to dispatch."""
    inv_id = ship_item.source_inventory_id or po_item.source_inventory_id
    if inv_id is None:
        return None

    if _has_movement(db, ship_item.id, InventoryMovementType.RESERVE_FOR_SHIPMENT):
        return None

    inv = _lock_inventory_row(db, inv_id)
    if inv.free_quantity < ship_item.shipped_quantity:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INSUFFICIENT_FREE_STOCK",
            f"Insufficient free stock in inventory '{inv.id}': available free={inv.free_quantity}, requested={ship_item.shipped_quantity}.",
        )

    before_avail = inv.available_quantity
    before_res = inv.reserved_quantity
    inv.reserved_quantity = before_res + ship_item.shipped_quantity

    mv = InventoryFulfilmentMovement(
        inventory_id=inv.id,
        purchase_order_item_id=po_item.id,
        shipment_item_id=ship_item.id,
        actor_user_id=actor_user_id,
        movement_type=InventoryMovementType.RESERVE_FOR_SHIPMENT,
        quantity=ship_item.shipped_quantity,
        before_available=before_avail,
        after_available=inv.available_quantity,
        before_reserved=before_res,
        after_reserved=inv.reserved_quantity,
        notes=f"Reserved {ship_item.shipped_quantity} unit(s) for shipment allocation.",
    )
    db.add(mv)
    return mv


def dispatch_stock_for_shipment_item(
    db: Session,
    *,
    po_item: PurchaseOrderItem,
    ship_item: ShipmentItem,
    actor_user_id: Optional[UUID],
) -> Optional[InventoryFulfilmentMovement]:
    """Idempotently deduct physical stock on shipment dispatch without double-deducting."""
    inv_id = ship_item.source_inventory_id or po_item.source_inventory_id
    if inv_id is None:
        return None

    if _has_movement(db, ship_item.id, InventoryMovementType.STOCK_DISPATCHED):
        return None

    inv = _lock_inventory_row(db, inv_id)
    was_reserved = _has_movement(db, ship_item.id, InventoryMovementType.RESERVE_FOR_SHIPMENT)

    before_avail = inv.available_quantity
    before_res = inv.reserved_quantity

    if before_avail < ship_item.shipped_quantity:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INSUFFICIENT_AVAILABLE_STOCK",
            f"Inventory '{inv.id}' has available_quantity={before_avail}, below shipped_quantity={ship_item.shipped_quantity}.",
        )

    if was_reserved and before_res >= ship_item.shipped_quantity:
        inv.reserved_quantity = before_res - ship_item.shipped_quantity
        inv.available_quantity = before_avail - ship_item.shipped_quantity
    else:
        if inv.free_quantity < ship_item.shipped_quantity:
            raise AppException(
                status.HTTP_409_CONFLICT,
                "INSUFFICIENT_FREE_STOCK",
                f"Insufficient unreserved stock in inventory '{inv.id}' for dispatch.",
            )
        inv.available_quantity = before_avail - ship_item.shipped_quantity

    mv = InventoryFulfilmentMovement(
        inventory_id=inv.id,
        purchase_order_item_id=po_item.id,
        shipment_item_id=ship_item.id,
        actor_user_id=actor_user_id,
        movement_type=InventoryMovementType.STOCK_DISPATCHED,
        quantity=ship_item.shipped_quantity,
        before_available=before_avail,
        after_available=inv.available_quantity,
        before_reserved=before_res,
        after_reserved=inv.reserved_quantity,
        notes=f"Deducted {ship_item.shipped_quantity} unit(s) upon physical shipment dispatch.",
    )
    db.add(mv)
    return mv


def release_reservation_for_cancelled_item(
    db: Session,
    *,
    po_item: PurchaseOrderItem,
    ship_item: ShipmentItem,
    actor_user_id: Optional[UUID],
) -> Optional[InventoryFulfilmentMovement]:
    """Release pre-dispatch shipment reservation ONLY if reserved and NOT yet dispatched."""
    inv_id = ship_item.source_inventory_id or po_item.source_inventory_id
    if inv_id is None:
        return None

    if _has_movement(db, ship_item.id, InventoryMovementType.STOCK_DISPATCHED):
        # Physical stock already left the warehouse — NEVER silently restore on post-dispatch cancellation!
        return None
    if not _has_movement(db, ship_item.id, InventoryMovementType.RESERVE_FOR_SHIPMENT):
        return None
    if _has_movement(db, ship_item.id, InventoryMovementType.RELEASE_RESERVATION):
        return None

    inv = _lock_inventory_row(db, inv_id)
    if inv.reserved_quantity < ship_item.shipped_quantity:
        return None

    before_avail = inv.available_quantity
    before_res = inv.reserved_quantity
    inv.reserved_quantity = before_res - ship_item.shipped_quantity

    mv = InventoryFulfilmentMovement(
        inventory_id=inv.id,
        purchase_order_item_id=po_item.id,
        shipment_item_id=ship_item.id,
        actor_user_id=actor_user_id,
        movement_type=InventoryMovementType.RELEASE_RESERVATION,
        quantity=ship_item.shipped_quantity,
        before_available=before_avail,
        after_available=inv.available_quantity,
        before_reserved=before_res,
        after_reserved=inv.reserved_quantity,
        notes=f"Released {ship_item.shipped_quantity} reserved unit(s) from pre-dispatch shipment cancellation.",
    )
    db.add(mv)
    return mv


def restock_verified_return_for_item(
    db: Session,
    *,
    po_item: PurchaseOrderItem,
    ship_item: ShipmentItem,
    actor_user_id: Optional[UUID],
    notes: Optional[str] = None,
) -> Optional[InventoryFulfilmentMovement]:
    """Explicitly restore physical stock ONLY after verified physical return of dispatched units."""
    inv_id = ship_item.source_inventory_id or po_item.source_inventory_id
    if inv_id is None:
        return None
    if not _has_movement(db, ship_item.id, InventoryMovementType.STOCK_DISPATCHED):
        return None
    if _has_movement(db, ship_item.id, InventoryMovementType.RETURN_RESTOCK_VERIFIED):
        return None

    inv = _lock_inventory_row(db, inv_id)
    before_avail = inv.available_quantity
    before_res = inv.reserved_quantity
    inv.available_quantity = before_avail + ship_item.shipped_quantity

    mv = InventoryFulfilmentMovement(
        inventory_id=inv.id,
        purchase_order_item_id=po_item.id,
        shipment_item_id=ship_item.id,
        actor_user_id=actor_user_id,
        movement_type=InventoryMovementType.RETURN_RESTOCK_VERIFIED,
        quantity=ship_item.shipped_quantity,
        before_available=before_avail,
        after_available=inv.available_quantity,
        before_reserved=before_res,
        after_reserved=inv.reserved_quantity,
        notes=notes or f"Restocked {ship_item.shipped_quantity} verified returned unit(s).",
    )
    db.add(mv)
    return mv


def list_shipment_inventory_movements(
    db: Session,
    shipment_id: UUID,
    caller: CallerContext,
) -> List[InventoryMovementResponse]:
    """Return supplier-scoped stock ledger movements for a Shipment (hidden from buyers/outsiders)."""
    shipment = db.get(Shipment, shipment_id)
    if shipment is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "SHIPMENT_NOT_FOUND", "Shipment not found.")
    if caller.role != UserRole.NETWORK_ADMIN and caller.organization_id != shipment.supplier_organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "SUPPLIER_OWNER_REQUIRED",
            "Inventory stock movement audit logs are restricted to the supplying organization.",
        )

    ship_item_ids = list(
        db.execute(select(ShipmentItem.id).where(ShipmentItem.shipment_id == shipment_id)).scalars().all()
    )
    if not ship_item_ids:
        return []
    rows = db.execute(
        select(InventoryFulfilmentMovement)
        .where(InventoryFulfilmentMovement.shipment_item_id.in_(ship_item_ids))
        .order_by(InventoryFulfilmentMovement.created_at.asc())
    ).scalars().all()
    return [InventoryMovementResponse.model_validate(r) for r in rows]


def list_inventory_fulfilment_movements(
    db: Session,
    inventory_id: UUID,
    caller: CallerContext,
) -> List[InventoryMovementResponse]:
    """Return fulfilment ledger movements for a specific Inventory listing (owner-only)."""
    inv = db.get(Inventory, inventory_id)
    if inv is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "INVENTORY_NOT_FOUND", "Inventory listing not found.")
    if caller.role != UserRole.NETWORK_ADMIN and caller.organization_id != inv.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "INVENTORY_ACCESS_DENIED",
            "You do not have permission to view this inventory ledger.",
        )
    rows = db.execute(
        select(InventoryFulfilmentMovement)
        .where(InventoryFulfilmentMovement.inventory_id == inventory_id)
        .order_by(InventoryFulfilmentMovement.created_at.asc())
    ).scalars().all()
    return [InventoryMovementResponse.model_validate(r) for r in rows]
