import logging
from datetime import datetime, timezone
from typing import List, Optional, Tuple
from uuid import UUID, uuid4

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException, not_found
from app.core.rbac import ensure_org_access, ensure_owner_or_admin
from app.db.enums import InventoryVerificationStatus, PartCondition, VerificationStatus
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.inventory.schemas import (
    InventoryCreateRequest,
    InventoryUpdateRequest,
    InventoryVerifyRequest,
)
from app.modules.normalization.models import Part
from app.modules.organizations.models import Organization, VerificationLog

logger = logging.getLogger("partsync.inventory")

_INV_TO_LOG_STATUS = {
    InventoryVerificationStatus.PENDING: VerificationStatus.PENDING,
    InventoryVerificationStatus.VERIFIED: VerificationStatus.VERIFIED,
    InventoryVerificationStatus.FLAGGED: VerificationStatus.SUSPENDED,
}


def create_inventory_item(
    db: Session,
    payload: InventoryCreateRequest,
    current_user: User,
) -> Inventory:
    """Create a manual inventory record for current_user's verified organization."""
    org = db.execute(
        select(Organization).where(Organization.id == current_user.organization_id)
    ).scalar_one_or_none()
    if org is None:
        raise not_found("ORGANIZATION_NOT_FOUND", "Caller organization not found.")
    if org.verification_status != VerificationStatus.VERIFIED:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "ORG_NOT_VERIFIED",
            "Only verified organizations can list inventory.",
        )

    part = db.execute(select(Part.id).where(Part.id == payload.part_id)).scalar_one_or_none()
    if part is None:
        raise not_found("PART_NOT_FOUND", "Canonical part does not exist.")

    duplicate = db.execute(
        select(Inventory.id).where(
            Inventory.organization_id == current_user.organization_id,
            Inventory.part_id == payload.part_id,
            Inventory.condition == payload.condition,
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVENTORY_DUPLICATE",
            "An inventory listing for this part and condition already exists in your organization.",
        )

    now = datetime.now(timezone.utc)
    item = Inventory(
        id=uuid4(),
        organization_id=current_user.organization_id,
        part_id=payload.part_id,
        original_part_number=payload.original_part_number,
        original_name=payload.original_name,
        condition=payload.condition,
        available_quantity=payload.available_quantity,
        reserved_quantity=payload.reserved_quantity,
        unit_price=payload.unit_price,
        currency=payload.currency,
        warehouse_location=payload.warehouse_location,
        verification_status=InventoryVerificationStatus.VERIFIED,
        last_verified_at=now,
        is_synthetic=payload.is_synthetic,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    logger.info(
        "inventory_created id=%s org_id=%s user_id=%s qty=%s",
        item.id,
        item.organization_id,
        current_user.id,
        item.available_quantity,
    )
    return item


def list_my_inventory(
    db: Session,
    current_user: User,
    q: Optional[str] = None,
    condition: Optional[PartCondition] = None,
    verification_status: Optional[InventoryVerificationStatus] = None,
    in_stock_only: bool = False,
    part_id: Optional[UUID] = None,
    page: int = 1,
    page_size: int = 20,
) -> Tuple[List[Inventory], int]:
    """List inventory strictly scoped to current_user.organization_id with filtering & pagination."""
    query = select(Inventory).where(Inventory.organization_id == current_user.organization_id)

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        query = query.where(
            or_(
                Inventory.original_name.ilike(pattern),
                Inventory.original_part_number.ilike(pattern),
            )
        )
    if condition is not None:
        query = query.where(Inventory.condition == condition)
    if verification_status is not None:
        query = query.where(Inventory.verification_status == verification_status)
    if in_stock_only:
        query = query.where((Inventory.available_quantity - Inventory.reserved_quantity) > 0)
    if part_id is not None:
        query = query.where(Inventory.part_id == part_id)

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
    refresh_verification = bool(updates.pop("refresh_verification", False))
    if not updates and not refresh_verification:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_UPDATE",
            "At least one updatable field must be provided.",
        )

    new_available = updates.get("available_quantity", item.available_quantity)
    new_reserved = updates.get("reserved_quantity", item.reserved_quantity)
    if new_reserved > new_available:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_QUANTITY",
            "reserved_quantity cannot exceed available_quantity.",
        )

    if "condition" in updates and updates["condition"] != item.condition:
        conflict = db.execute(
            select(Inventory.id).where(
                Inventory.organization_id == item.organization_id,
                Inventory.part_id == item.part_id,
                Inventory.condition == updates["condition"],
                Inventory.id != item.id,
            )
        ).scalar_one_or_none()
        if conflict is not None:
            raise AppException(
                status.HTTP_409_CONFLICT,
                "INVENTORY_DUPLICATE",
                "Another inventory record with this part and condition already exists.",
            )

    prev_qty = item.available_quantity
    for field, value in updates.items():
        setattr(item, field, value)

    if refresh_verification:
        item.last_verified_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(item)
    logger.info(
        "inventory_updated id=%s org_id=%s user_id=%s prev_qty=%s new_qty=%s",
        item.id,
        item.organization_id,
        current_user.id,
        prev_qty,
        item.available_quantity,
    )
    return item


def verify_inventory_item(
    db: Session,
    inventory_id: UUID,
    payload: InventoryVerifyRequest,
    current_user: User,
) -> Inventory:
    """Verify or flag an inventory listing, update last_verified_at, and record a VerificationLog."""
    item = db.execute(select(Inventory).where(Inventory.id == inventory_id)).scalar_one_or_none()
    if item is None:
        raise not_found("INVENTORY_NOT_FOUND", "Inventory item not found.")

    ensure_org_access(current_user, item.organization_id, allow_network_admin=True)

    if payload.available_quantity is not None and payload.available_quantity < item.reserved_quantity:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_QUANTITY",
            "available_quantity cannot be less than reserved_quantity.",
        )

    previous_status = item.verification_status
    if payload.available_quantity is not None:
        item.available_quantity = payload.available_quantity
    item.verification_status = payload.verification_status
    item.last_verified_at = datetime.now(timezone.utc)

    reason_text = f"[INVENTORY:{item.id}] {payload.reason}" if payload.reason else f"[INVENTORY:{item.id}] Stock verified"
    log = VerificationLog(
        id=uuid4(),
        organization_id=item.organization_id,
        admin_user_id=current_user.id,
        previous_status=_INV_TO_LOG_STATUS[previous_status],
        new_status=_INV_TO_LOG_STATUS[payload.verification_status],
        reason=reason_text,
    )
    db.add(log)
    db.commit()
    db.refresh(item)
    logger.info(
        "inventory_verified id=%s org_id=%s user_id=%s status=%s",
        item.id,
        item.organization_id,
        current_user.id,
        item.verification_status.value,
    )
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
            "Cannot delete stock that is currently reserved.",
        )

    db.delete(item)
    db.commit()
    logger.info(
        "inventory_deleted id=%s org_id=%s user_id=%s",
        inventory_id,
        item.organization_id,
        current_user.id,
    )
