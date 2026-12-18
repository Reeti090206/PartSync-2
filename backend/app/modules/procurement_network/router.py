from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.enums import PurchaseOrderStatus, QuotationStatus, RFQStatus
from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.organizations.dependencies import CallerContext
from app.modules.procurement_network import (
    comparison_service,
    po_service,
    quotation_service,
    rfq_service,
)
from app.modules.procurement_network.schemas import (
    ProcurementEventResponse,
    PurchaseOrderCreateRequest,
    PurchaseOrderListResponse,
    PurchaseOrderResponse,
    PurchaseOrderTransitionRequest,
    QuotationListResponse,
    QuotationResponse,
    QuotationSubmitRequest,
    QuoteComparisonResponse,
    RFQActionNoteRequest,
    RFQCreateRequest,
    RFQListResponse,
    RFQResponse,
    SelectQuotationRequest,
    SelectQuotationResponse,
)

router = APIRouter(tags=["Procurement Network"])


def _require_caller(current_user: User = Depends(get_current_user)) -> CallerContext:
    return CallerContext(
        role=current_user.role,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
    )


@router.post(
    "/api/v1/rfqs",
    response_model=RFQResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a draft or sent RFQ targeting verified suppliers",
)
@router.post(
    "/api/rfqs",
    response_model=RFQResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_rfq(
    payload: RFQCreateRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQResponse:
    return rfq_service.create_rfq(db, payload, caller)


@router.get(
    "/api/v1/rfqs",
    response_model=RFQListResponse,
    summary="List RFQs for caller's organization (buyer sent or supplier received)",
)
@router.get(
    "/api/rfqs",
    response_model=RFQListResponse,
    include_in_schema=False,
)
def list_rfqs(
    role_view: str = Query(default="all", pattern="^(all|buyer|supplier)$"),
    status_filter: Optional[RFQStatus] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQListResponse:
    return rfq_service.list_rfqs(
        db,
        caller,
        role_view=role_view,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/v1/rfqs/{rfq_id}",
    response_model=RFQResponse,
    summary="Get RFQ details and audit history",
)
@router.get(
    "/api/rfqs/{rfq_id}",
    response_model=RFQResponse,
    include_in_schema=False,
)
def get_rfq(
    rfq_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQResponse:
    return rfq_service.get_rfq_detail(db, rfq_id, caller)


@router.post(
    "/api/v1/rfqs/{rfq_id}/send",
    response_model=RFQResponse,
    summary="Send a DRAFT RFQ to targeted verified suppliers",
)
@router.post(
    "/api/rfqs/{rfq_id}/send",
    response_model=RFQResponse,
    include_in_schema=False,
)
def send_rfq(
    rfq_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQResponse:
    return rfq_service.send_rfq(db, rfq_id, caller)


@router.post(
    "/api/v1/rfqs/{rfq_id}/cancel",
    response_model=RFQResponse,
    summary="Cancel an open or draft RFQ",
)
@router.post(
    "/api/rfqs/{rfq_id}/cancel",
    response_model=RFQResponse,
    include_in_schema=False,
)
def cancel_rfq(
    rfq_id: UUID,
    payload: Optional[RFQActionNoteRequest] = None,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQResponse:
    return rfq_service.cancel_rfq(db, rfq_id, caller, payload)


@router.post(
    "/api/v1/rfqs/{rfq_id}/close",
    response_model=RFQResponse,
    summary="Close an open RFQ to new responses",
)
@router.post(
    "/api/rfqs/{rfq_id}/close",
    response_model=RFQResponse,
    include_in_schema=False,
)
def close_rfq(
    rfq_id: UUID,
    payload: Optional[RFQActionNoteRequest] = None,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQResponse:
    return rfq_service.close_rfq(db, rfq_id, caller, payload)


@router.post(
    "/api/v1/rfqs/{rfq_id}/decline",
    response_model=RFQResponse,
    summary="Decline an RFQ as a targeted supplier",
)
@router.post(
    "/api/rfqs/{rfq_id}/decline",
    response_model=RFQResponse,
    include_in_schema=False,
)
def decline_rfq(
    rfq_id: UUID,
    payload: Optional[RFQActionNoteRequest] = None,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> RFQResponse:
    return rfq_service.decline_rfq_as_supplier(db, rfq_id, caller, payload)


@router.post(
    "/api/v1/rfqs/{rfq_id}/quotations",
    response_model=QuotationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit or revise a supplier quotation for a targeted RFQ",
)
@router.post(
    "/api/rfqs/{rfq_id}/quotations",
    response_model=QuotationResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def submit_rfq_quotation(
    rfq_id: UUID,
    payload: QuotationSubmitRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuotationResponse:
    return quotation_service.submit_or_revise_rfq_quotation(db, rfq_id, payload, caller)


@router.get(
    "/api/v1/rfqs/{rfq_id}/quotations",
    response_model=list[QuotationResponse],
    summary="List quotations for an RFQ (buyers see all; suppliers see only their own)",
)
@router.get(
    "/api/rfqs/{rfq_id}/quotations",
    response_model=list[QuotationResponse],
    include_in_schema=False,
)
def list_rfq_quotations(
    rfq_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> list[QuotationResponse]:
    return quotation_service.list_rfq_quotations(db, rfq_id, caller)


@router.get(
    "/api/v1/quotations",
    response_model=QuotationListResponse,
    summary="List quotations for authenticated organization",
)
@router.get(
    "/api/quotations",
    response_model=QuotationListResponse,
    include_in_schema=False,
)
def list_quotations(
    role_view: str = Query(default="all", pattern="^(all|buyer|supplier)$"),
    status_filter: Optional[QuotationStatus] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuotationListResponse:
    return quotation_service.list_my_quotations(
        db,
        caller,
        role_view=role_view,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/v1/quotations/{quotation_id}",
    response_model=QuotationResponse,
    summary="Get quotation detail with immutable version history",
)
@router.get(
    "/api/quotations/{quotation_id}",
    response_model=QuotationResponse,
    include_in_schema=False,
)
def get_quotation(
    quotation_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuotationResponse:
    return quotation_service.get_quotation_detail(db, quotation_id, caller)


@router.put(
    "/api/v1/quotations/{quotation_id}",
    response_model=QuotationResponse,
    summary="Revise an active PENDING supplier quotation (preserves immutable history)",
)
@router.put(
    "/api/quotations/{quotation_id}",
    response_model=QuotationResponse,
    include_in_schema=False,
)
def revise_quotation(
    quotation_id: UUID,
    payload: QuotationSubmitRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuotationResponse:
    return quotation_service.revise_quotation_by_id(db, quotation_id, payload, caller)


@router.post(
    "/api/v1/quotations/{quotation_id}/withdraw",
    response_model=QuotationResponse,
    summary="Withdraw an active PENDING quotation as the submitting supplier",
)
@router.post(
    "/api/quotations/{quotation_id}/withdraw",
    response_model=QuotationResponse,
    include_in_schema=False,
)
def withdraw_quotation(
    quotation_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuotationResponse:
    return quotation_service.withdraw_quotation(db, quotation_id, caller)


@router.get(
    "/api/v1/rfqs/{rfq_id}/compare",
    response_model=QuoteComparisonResponse,
    summary="Compare supplier quotations for an RFQ without mixing currencies",
)
@router.get(
    "/api/rfqs/{rfq_id}/compare",
    response_model=QuoteComparisonResponse,
    include_in_schema=False,
)
def compare_rfq_quotations(
    rfq_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuoteComparisonResponse:
    return comparison_service.compare_rfq_quotations(db, rfq_id, caller)


@router.post(
    "/api/v1/rfqs/{rfq_id}/select-quotation",
    response_model=SelectQuotationResponse,
    summary="Select one winning supplier quotation for an RFQ",
)
@router.post(
    "/api/rfqs/{rfq_id}/select-quotation",
    response_model=SelectQuotationResponse,
    include_in_schema=False,
)
def select_winning_quotation(
    rfq_id: UUID,
    payload: SelectQuotationRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> SelectQuotationResponse:
    return comparison_service.select_winning_quotation(db, rfq_id, payload, caller)


@router.post(
    "/api/v1/quotations/{quotation_id}/reject",
    response_model=QuotationResponse,
    summary="Reject an individual PENDING quotation as the buyer organization",
)
@router.post(
    "/api/quotations/{quotation_id}/reject",
    response_model=QuotationResponse,
    include_in_schema=False,
)
def reject_quotation(
    quotation_id: UUID,
    payload: Optional[RFQActionNoteRequest] = None,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> QuotationResponse:
    return comparison_service.reject_quotation_as_buyer(
        db,
        quotation_id,
        caller,
        reason=payload.reason if payload else None,
    )


@router.post(
    "/api/v1/purchase-orders",
    response_model=PurchaseOrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Purchase Order from a valid quotation or verified supplier",
)
@router.post(
    "/api/purchase-orders",
    response_model=PurchaseOrderResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
def create_purchase_order(
    payload: PurchaseOrderCreateRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> PurchaseOrderResponse:
    return po_service.create_purchase_order(db, payload, caller)


@router.get(
    "/api/v1/purchase-orders",
    response_model=PurchaseOrderListResponse,
    summary="List Purchase Orders for caller's organization",
)
@router.get(
    "/api/purchase-orders",
    response_model=PurchaseOrderListResponse,
    include_in_schema=False,
)
def list_purchase_orders(
    role_view: str = Query(default="all", pattern="^(all|buyer|supplier)$"),
    status_filter: Optional[PurchaseOrderStatus] = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> PurchaseOrderListResponse:
    return po_service.list_purchase_orders(
        db,
        caller,
        role_view=role_view,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/api/v1/purchase-orders/{po_id}",
    response_model=PurchaseOrderResponse,
    summary="Get Purchase Order detail and audit event timeline",
)
@router.get(
    "/api/purchase-orders/{po_id}",
    response_model=PurchaseOrderResponse,
    include_in_schema=False,
)
def get_purchase_order(
    po_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> PurchaseOrderResponse:
    return po_service.get_purchase_order_detail(db, po_id, caller)


@router.post(
    "/api/v1/purchase-orders/{po_id}/transition",
    response_model=PurchaseOrderResponse,
    summary="Transition Purchase Order status with strict role and state-machine enforcement",
)
@router.post(
    "/api/purchase-orders/{po_id}/transition",
    response_model=PurchaseOrderResponse,
    include_in_schema=False,
)
def transition_purchase_order(
    po_id: UUID,
    payload: PurchaseOrderTransitionRequest,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> PurchaseOrderResponse:
    return po_service.transition_purchase_order(db, po_id, payload, caller)


@router.get(
    "/api/v1/purchase-orders/{po_id}/timeline",
    response_model=list[ProcurementEventResponse],
    summary="Get full combined RFQ-to-PO procurement timeline for a Purchase Order",
)
@router.get(
    "/api/purchase-orders/{po_id}/timeline",
    response_model=list[ProcurementEventResponse],
    include_in_schema=False,
)
def get_purchase_order_timeline(
    po_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> list[ProcurementEventResponse]:
    return po_service.get_purchase_order_timeline(db, po_id, caller)
