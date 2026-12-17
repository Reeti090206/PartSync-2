from typing import List, Tuple
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, not_found
from app.core.rbac import ensure_org_access, ensure_owner_or_admin
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.inventory.schemas import InventoryUpdateRequest


def list_my_inventory(
    db: Session,
    current_user: User,
    page: int = 1,
    page_size: int = 20,
) -> Tuple[List[Inventory], int]:
    """List inventory strictly scoped to current_user.organization_id."""
    query = select(Inventory).where(Inventory.organization_id == current_user.organization_id)
    total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
    items = (
        db.execute(
            query.order_by(Inventory.updated_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(items), int(total)


def get_inventory_item(
    db: Session,
    inventory_id: UUID,
    current_user: User,
) -> Inventory:
    """Fetch a private inventory record only if it belongs to current_user.organization_id."""
    item = db.execute(select(Inventory).where(Inventory.id == inventory_id)).scalar_one_or_none()
    if item is None:
        raise not_found("INVENTORY_NOT_FOUND", "Inventory item not found.")

    ensure_org_access(current_user, item.organization_id, allow_network_admin=False)
    return item


def update_inventory_item(
    db: Session,
    inventory_id: UUID,
    payload: InventoryUpdateRequest,
    current_user: User,
) -> Inventory:
    """Update an inventory item strictly within current_user's organization."""
    item = db.execute(select(Inventory).where(Inventory.id == inventory_id)).scalar_one_or_none()
    if item is None:
        raise not_found("INVENTORY_NOT_FOUND", "Inventory item not found.")

    ensure_org_access(current_user, item.organization_id, allow_network_admin=False)

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_UPDATE",
            "At least one field must be provided.",
        )

    if "available_quantity" in updates and updates["available_quantity"] < item.reserved_quantity:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_QUANTITY",
            "available_quantity cannot be less than reserved_quantity.",
        )

    for field, value in updates.items():
        setattr(item, field, value)

    db.commit()
    db.refresh(item)
    return item


def delete_inventory_item(
    db: Session,
    inventory_id: UUID,
    current_user: User,
) -> None:
    """Delete an inventory item (restricted to organization owner or network admin)."""
    item = db.execute(select(Inventory).where(Inventory.id == inventory_id)).scalar_one_or_none()
    if item is None:
        raise not_found("INVENTORY_NOT_FOUND", "Inventory item not found.")

    ensure_owner_or_admin(current_user, item.organization_id)

    if item.reserved_quantity > 0:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "ACTIVE_RESERVATIONS_EXIST",
            "Cannot delete inventory with active reservations.",
        )

    db.delete(item)
    db.commit()
