from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.enums import ShipmentStatus
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.logistics import exception_service, inventory_reconciliation, lifecycle, pod_service, shipment_service
from app.modules.logistics.carriers import list_registered_carriers
from app.modules.logistics.schemas import (
    BackorderCancelRequest,
    CarrierAdapterInfoResponse,
    DeliveryConfirmRequest,
    DeliveryConfirmationResponse,
    DeliveryExceptionCreateRequest,
    DeliveryExceptionResolveRequest,
    DeliveryExceptionResponse,
    EligiblePurchaseOrderListResponse,
    InventoryMovementResponse,
    ManualTrackingUpdateRequest,
    PurchaseOrderFulfilmentResponse,
    ShipmentCreateRequest,
    ShipmentDispatchRequest,
    ShipmentListResponse,
    ShipmentMilestoneResponse,
    ShipmentResponse,
    ShipmentStatusUpdateRequest,
)
from app.modules.organizations.dependencies import CallerContext

router = APIRouter(tags=["Logistics"])


def _require_caller(current_user: User = Depends(get_current_user)) -> CallerContext:
    return CallerContext(
        role=current_user.role,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
    )


@router.get(
    "/api/v1/logistics/carriers",
    response_model=list[CarrierAdapterInfoResponse],
    summary="List registered carrier tracking adapters and supported modes",
)
@router.get(
    "/api/logistics/carriers",
    response_model=list[CarrierAdapterInfoResponse],
    include_in_schema=False,
)
def get_registered_carriers(
    _caller: CallerContext = Depends(_require_caller),
) -> list[CarrierAdapterInfoResponse]:
    return [CarrierAdapterInfoResponse(**row) for row in list_registered_carriers()]


@router.get(
    "/api/v1/logistics/eligible-purchase-orders",
    response_model=EligiblePurchaseOrderListResponse,
    summary="List supplier Purchase Orders eligible for shipment creation and partial fulfilment",
)
@router.get(
    "/api/logistics/eligible-purchase-orders",
    response_model=EligiblePurchaseOrderListResponse,
    include_in_schema=False,
)
def list_eligible_pos(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> EligiblePurchaseOrderListResponse:
    return shipment_service.list_eligible_purchase_orders(db, caller, page=page, page_size=page_size)


@router.get(
    "/api/v1/purchase-orders/{po_id}/fulfilment",
    response_model=PurchaseOrderFulfilmentResponse,
    summary="Get line-level and shipment-level fulfilment progress for a Purchase Order",
)
@router.get(
    "/api/purchase-orders/{po_id}/fulfilment",
    response_model=PurchaseOrderFulfilmentResponse,
    include_in_schema=False,
)
def get_po_fulfilment(
    po_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> PurchaseOrderFulfilmentResponse:
    return shipment_service.get_po_fulfilment(db, po_id, caller)


@router.post(
    "/api/v1/purchase-orders/{po_id}/cancel-backorder",
    response_model=PurchaseOrderFulfilmentResponse,
    summary="Cancel remaining unallocated backorder quantity on a Purchase Order",
)
@router.post(
    "/api/purchase-orders/{po_id}/cancel-backorder",
    response_model=PurchaseOrderFulfilmentResponse,
    include_in_schema=False,
)
def cancel_po_backorder(
    po_id: UUID,
    payload: BackorderCancelRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> PurchaseOrderFulfilmentResponse:
    return shipment_service.cancel_po_backorder(db, po_id, payload, caller)


@router.post(
    "/api/v1/shipments",
    response_model=ShipmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create (and optionally dispatch) a Shipment for an eligible Purchase Order",
)
@router.post(
    "/api/shipments",
    response_model=ShipmentResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_shipment(
    payload: ShipmentCreateRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return shipment_service.create_shipment(db, payload, caller)


@router.get(
    "/api/v1/shipments",
    response_model=ShipmentListResponse,
    summary="List shipments visible to caller's organization (supplier or buyer)",
)
@router.get(
    "/api/shipments",
    response_model=ShipmentListResponse,
    include_in_schema=False,
)
def list_shipments(
    role_view: str = Query(default="all", pattern="^(all|buyer|supplier)$"),
    status_filter: Optional[ShipmentStatus] = Query(default=None, alias="status"),
    purchase_order_id: Optional[UUID] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentListResponse:
    return shipment_service.list_shipments(
        db,
        caller,
        role_view=role_view,
        status_filter=status_filter,
        purchase_order_id=purchase_order_id,
        q=q,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/v1/shipments/{shipment_id}",
    response_model=ShipmentResponse,
    summary="Get detailed shipment tracking, milestones, POD, and exceptions",
)
@router.get(
    "/api/shipments/{shipment_id}",
    response_model=ShipmentResponse,
    include_in_schema=False,
)
def get_shipment(
    shipment_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return shipment_service.get_shipment_detail(db, shipment_id, caller)


@router.post(
    "/api/v1/shipments/{shipment_id}/dispatch",
    response_model=ShipmentResponse,
    summary="Dispatch a CREATED or READY_FOR_DISPATCH shipment",
)
@router.post(
    "/api/shipments/{shipment_id}/dispatch",
    response_model=ShipmentResponse,
    include_in_schema=False,
)
def dispatch_shipment(
    shipment_id: UUID,
    payload: ShipmentDispatchRequest = ShipmentDispatchRequest(),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return shipment_service.dispatch_shipment(db, shipment_id, payload, caller)


@router.post(
    "/api/v1/shipments/{shipment_id}/tracking-events",
    response_model=ShipmentResponse,
    summary="Append a standardized manual carrier tracking update to a shipment",
)
@router.post(
    "/api/shipments/{shipment_id}/tracking-events",
    response_model=ShipmentResponse,
    include_in_schema=False,
)
def add_tracking_event(
    shipment_id: UUID,
    payload: ManualTrackingUpdateRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return shipment_service.add_manual_tracking_event(db, shipment_id, payload, caller)


@router.post(
    "/api/v1/shipments/{shipment_id}/status",
    response_model=ShipmentResponse,
    summary="Transition Shipment lifecycle status with state-machine and role checks",
)
@router.post(
    "/api/shipments/{shipment_id}/status",
    response_model=ShipmentResponse,
    include_in_schema=False,
)
def transition_shipment_status(
    shipment_id: UUID,
    payload: ShipmentStatusUpdateRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return lifecycle.transition_shipment_status(db, shipment_id, payload, caller)


@router.get(
    "/api/v1/shipments/{shipment_id}/milestones",
    response_model=list[ShipmentMilestoneResponse],
    summary="List chronological delivery milestones for a shipment",
)
@router.get(
    "/api/shipments/{shipment_id}/milestones",
    response_model=list[ShipmentMilestoneResponse],
    include_in_schema=False,
)
def get_shipment_milestones(
    shipment_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> list[ShipmentMilestoneResponse]:
    return pod_service.list_shipment_milestones(db, shipment_id, caller)


@router.post(
    "/api/v1/shipments/{shipment_id}/confirm-delivery",
    response_model=ShipmentResponse,
    summary="Confirm Proof of Delivery as the receiving buyer organization",
)
@router.post(
    "/api/shipments/{shipment_id}/confirm-delivery",
    response_model=ShipmentResponse,
    include_in_schema=False,
)
def confirm_shipment_delivery(
    shipment_id: UUID,
    payload: DeliveryConfirmRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return pod_service.confirm_delivery(db, shipment_id, payload, caller)


@router.get(
    "/api/v1/shipments/{shipment_id}/delivery-confirmation",
    response_model=DeliveryConfirmationResponse,
    summary="Retrieve sanitized Proof-of-Delivery summary for a confirmed shipment",
)
@router.get(
    "/api/shipments/{shipment_id}/delivery-confirmation",
    response_model=DeliveryConfirmationResponse,
    include_in_schema=False,
)
def get_delivery_confirmation(
    shipment_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> DeliveryConfirmationResponse:
    return pod_service.get_delivery_confirmation(db, shipment_id, caller)


@router.post(
    "/api/v1/shipments/{shipment_id}/exceptions",
    response_model=ShipmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Report a delivery delay, damage, loss, failed attempt, or return exception",
)
@router.post(
    "/api/shipments/{shipment_id}/exceptions",
    response_model=ShipmentResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def report_exception(
    shipment_id: UUID,
    payload: DeliveryExceptionCreateRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ShipmentResponse:
    return exception_service.report_delivery_exception(db, shipment_id, payload, caller)


@router.get(
    "/api/v1/shipments/{shipment_id}/exceptions",
    response_model=list[DeliveryExceptionResponse],
    summary="List delivery exceptions reported for a shipment",
)
@router.get(
    "/api/shipments/{shipment_id}/exceptions",
    response_model=list[DeliveryExceptionResponse],
    include_in_schema=False,
)
def list_exceptions(
    shipment_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> list[DeliveryExceptionResponse]:
    return exception_service.list_shipment_exceptions(db, shipment_id, caller)


@router.post(
    "/api/v1/shipments/{shipment_id}/exceptions/{exception_id}/resolve",
    response_model=DeliveryExceptionResponse,
    summary="Update resolution status and audit notes on a delivery exception",
)
@router.post(
    "/api/shipments/{shipment_id}/exceptions/{exception_id}/resolve",
    response_model=DeliveryExceptionResponse,
    include_in_schema=False,
)
def resolve_exception(
    shipment_id: UUID,
    exception_id: UUID,
    payload: DeliveryExceptionResolveRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> DeliveryExceptionResponse:
    return exception_service.resolve_delivery_exception(db, shipment_id, exception_id, payload, caller)


@router.get(
    "/api/v1/shipments/{shipment_id}/inventory-movements",
    response_model=list[InventoryMovementResponse],
    summary="List supplier-scoped inventory fulfilment movements for a shipment",
)
@router.get(
    "/api/shipments/{shipment_id}/inventory-movements",
    response_model=list[InventoryMovementResponse],
    include_in_schema=False,
)
def get_shipment_inventory_movements(
    shipment_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> list[InventoryMovementResponse]:
    return inventory_reconciliation.list_shipment_inventory_movements(db, shipment_id, caller)


@router.get(
    "/api/v1/logistics/inventory/{inventory_id}/movements",
    response_model=list[InventoryMovementResponse],
    summary="List fulfilment stock ledger entries for an inventory listing (supplier-only)",
)
@router.get(
    "/api/logistics/inventory/{inventory_id}/movements",
    response_model=list[InventoryMovementResponse],
    include_in_schema=False,
)
def get_inventory_movements(
    inventory_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> list[InventoryMovementResponse]:
    return inventory_reconciliation.list_inventory_fulfilment_movements(db, inventory_id, caller)
