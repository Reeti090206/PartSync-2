from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.pagination import PaginatedResponse
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user, require_owner
from app.modules.auth.models import User
from app.modules.inventory import service
from app.modules.inventory.schemas import InventoryItemResponse, InventoryUpdateRequest

router = APIRouter(prefix="/api/v1/inventory", tags=["Inventory"])


@router.get(
    "",
    response_model=PaginatedResponse[InventoryItemResponse],
    summary="List private inventory for the authenticated user's organization",
)
def list_my_inventory(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PaginatedResponse[InventoryItemResponse]:
    items, total = service.list_my_inventory(db, current_user, page=page, page_size=page_size)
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
