from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.pagination import PaginatedResponse
from app.db.enums import InventoryVerificationStatus, PartCondition
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user, require_owner
from app.modules.auth.models import User
from app.modules.inventory import service
from app.modules.inventory.schemas import (
    InventoryCreateRequest,
    InventoryItemResponse,
    InventoryUpdateRequest,
    InventoryVerifyRequest,
)

router = APIRouter(prefix="/api/v1/inventory", tags=["Inventory"])


@router.post(
    "",
    response_model=InventoryItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a manual inventory record for the authenticated organization",
)
def create_inventory_item(
    payload: InventoryCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventoryItemResponse:
    item = service.create_inventory_item(db, payload, current_user)
    return InventoryItemResponse.model_validate(item)


@router.get(
    "",
    response_model=PaginatedResponse[InventoryItemResponse],
    summary="List private inventory for the authenticated user's organization",
)
def list_my_inventory(
    q: Optional[str] = Query(default=None),
    condition: Optional[PartCondition] = Query(default=None),
    verification_status: Optional[InventoryVerificationStatus] = Query(default=None),
    in_stock_only: bool = Query(default=False),
    part_id: Optional[UUID] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[InventoryItemResponse]:
    items, total = service.list_my_inventory(
        db=db,
        current_user=current_user,
        q=q,
        condition=condition,
        verification_status=verification_status,
        in_stock_only=in_stock_only,
        part_id=part_id,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[InventoryItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/{inventory_id}",
    response_model=InventoryItemResponse,
    summary="Get a private inventory item (organization-isolated)",
)
def get_inventory_item(
    inventory_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventoryItemResponse:
    item = service.get_inventory_item(db, inventory_id, current_user)
    return InventoryItemResponse.model_validate(item)


@router.patch(
    "/{inventory_id}",
    response_model=InventoryItemResponse,
    summary="Update a private inventory item (organization-isolated)",
)
def update_inventory_item(
    inventory_id: UUID,
    payload: InventoryUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventoryItemResponse:
    item = service.update_inventory_item(db, inventory_id, payload, current_user)
    return InventoryItemResponse.model_validate(item)


@router.post(
    "/{inventory_id}/verify",
    response_model=InventoryItemResponse,
    summary="Verify inventory stock freshness, update last_verified_at, and record audit log",
)
def verify_inventory_item(
    inventory_id: UUID,
    payload: InventoryVerifyRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> InventoryItemResponse:
    item = service.verify_inventory_item(db, inventory_id, payload, current_user)
    return InventoryItemResponse.model_validate(item)


@router.delete(
    "/{inventory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an inventory item (owner-only within organization)",
)
def delete_inventory_item(
    inventory_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_owner),
) -> None:
    service.delete_inventory_item(db, inventory_id, current_user)
