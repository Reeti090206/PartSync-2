"""Controlled Shipment lifecycle transitions, idempotency, and PO/inventory synchronization (Checkpoint 7.5)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Set, Tuple
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.db.enums import (
    FulfilmentStatus,
    PurchaseOrderStatus,
    ShipmentMilestoneCode,
    ShipmentStatus,
    UserRole,
)
from app.modules.logistics.carriers import (
    STATUS_TO_MILESTONE,
    get_carrier_adapter,
    validate_tracking_reference,
)
from app.modules.logistics.inventory_reconciliation import (
    release_reservation_for_cancelled_item,
    restock_verified_return_for_item,
)
from app.modules.logistics.models import (
    Shipment,
    ShipmentMilestone,
    ShipmentTrackingEvent,
)
from app.modules.logistics.notification_helpers import notify_shipment_event
from app.modules.logistics.schemas import ShipmentResponse, ShipmentStatusUpdateRequest
from app.modules.logistics.shipment_service import (
    _execute_dispatch_in_tx,
    _load_shipment_with_access,
    build_shipment_response,
    recompute_po_fulfilment_status,
)
from app.modules.organizations.dependencies import CallerContext
from app.modules.procurement_network.events import record_procurement_event
from app.modules.procurement_network.models import PurchaseOrder, PurchaseOrderItem

TERMINAL_SHIPMENT_STATUSES: Set[ShipmentStatus] = {
    ShipmentStatus.DELIVERED,
    ShipmentStatus.CANCELLED,
    ShipmentStatus.LOST,
    ShipmentStatus.RETURNED,
}

# Allowed transitions: (from_status, to_status) -> allowed party ("SUPPLIER" or "BOTH")
_SHIPMENT_TRANSITIONS: Dict[Tuple[ShipmentStatus, ShipmentStatus], str] = {
    (ShipmentStatus.CREATED, ShipmentStatus.READY_FOR_DISPATCH): "SUPPLIER",
    (ShipmentStatus.CREATED, ShipmentStatus.DISPATCHED): "SUPPLIER",
    (ShipmentStatus.CREATED, ShipmentStatus.CANCELLED): "SUPPLIER",
    (ShipmentStatus.READY_FOR_DISPATCH, ShipmentStatus.DISPATCHED): "SUPPLIER",
    (ShipmentStatus.READY_FOR_DISPATCH, ShipmentStatus.CANCELLED): "SUPPLIER",
    (ShipmentStatus.DISPATCHED, ShipmentStatus.PICKED_UP): "SUPPLIER",
    (ShipmentStatus.DISPATCHED, ShipmentStatus.IN_TRANSIT): "SUPPLIER",
    (ShipmentStatus.DISPATCHED, ShipmentStatus.DELAYED): "SUPPLIER",
    (ShipmentStatus.DISPATCHED, ShipmentStatus.LOST): "SUPPLIER",
    (ShipmentStatus.DISPATCHED, ShipmentStatus.CANCELLED): "SUPPLIER",
    (ShipmentStatus.PICKED_UP, ShipmentStatus.IN_TRANSIT): "SUPPLIER",
    (ShipmentStatus.PICKED_UP, ShipmentStatus.OUT_FOR_DELIVERY): "SUPPLIER",
    (ShipmentStatus.PICKED_UP, ShipmentStatus.DELAYED): "SUPPLIER",
    (ShipmentStatus.PICKED_UP, ShipmentStatus.LOST): "SUPPLIER",
    (ShipmentStatus.IN_TRANSIT, ShipmentStatus.OUT_FOR_DELIVERY): "SUPPLIER",
    (ShipmentStatus.IN_TRANSIT, ShipmentStatus.DELAYED): "SUPPLIER",
    (ShipmentStatus.IN_TRANSIT, ShipmentStatus.DELIVERED): "BOTH",
    (ShipmentStatus.IN_TRANSIT, ShipmentStatus.DELIVERY_FAILED): "SUPPLIER",
    (ShipmentStatus.IN_TRANSIT, ShipmentStatus.LOST): "SUPPLIER",
    (ShipmentStatus.IN_TRANSIT, ShipmentStatus.RETURNED): "SUPPLIER",
    (ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.DELIVERED): "BOTH",
    (ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.DELIVERY_FAILED): "SUPPLIER",
    (ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.DELAYED): "SUPPLIER",
    (ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.LOST): "SUPPLIER",
    (ShipmentStatus.OUT_FOR_DELIVERY, ShipmentStatus.RETURNED): "SUPPLIER",
    (ShipmentStatus.DELAYED, ShipmentStatus.IN_TRANSIT): "SUPPLIER",
    (ShipmentStatus.DELAYED, ShipmentStatus.OUT_FOR_DELIVERY): "SUPPLIER",
    (ShipmentStatus.DELAYED, ShipmentStatus.DELIVERED): "BOTH",
    (ShipmentStatus.DELAYED, ShipmentStatus.DELIVERY_FAILED): "SUPPLIER",
    (ShipmentStatus.DELAYED, ShipmentStatus.LOST): "SUPPLIER",
    (ShipmentStatus.DELAYED, ShipmentStatus.RETURNED): "SUPPLIER",
    (ShipmentStatus.DELIVERY_FAILED, ShipmentStatus.OUT_FOR_DELIVERY): "SUPPLIER",
    (ShipmentStatus.DELIVERY_FAILED, ShipmentStatus.IN_TRANSIT): "SUPPLIER",
    (ShipmentStatus.DELIVERY_FAILED, ShipmentStatus.DELIVERED): "BOTH",
    (ShipmentStatus.DELIVERY_FAILED, ShipmentStatus.LOST): "SUPPLIER",
    (ShipmentStatus.DELIVERY_FAILED, ShipmentStatus.RETURNED): "SUPPLIER",
}


def apply_shipment_delivered_sync(db: Session, shipment: Shipment, delivered_at: datetime) -> None:
    """Update ShipmentItem and PurchaseOrderItem delivered quantities and recompute PO status."""
    shipment.actual_delivery_date = shipment.actual_delivery_date or delivered_at
    po = db.get(PurchaseOrder, shipment.purchase_order_id)
    for si in shipment.items:
        delta = max(0, si.shipped_quantity - si.delivered_quantity)
        if delta > 0:
            si.delivered_quantity = si.shipped_quantity
            po_item = db.get(PurchaseOrderItem, si.purchase_order_item_id)
            if po_item is not None:
                po_item.delivered_quantity += delta

    if po is not None:
        fs = recompute_po_fulfilment_status(db, po)
        if fs == FulfilmentStatus.FULFILLED and po.status in {
            PurchaseOrderStatus.ACKNOWLEDGED,
            PurchaseOrderStatus.PROCESSING,
            PurchaseOrderStatus.SHIPPED,
        }:
            po.status = PurchaseOrderStatus.DELIVERED
            po.delivered_at = po.delivered_at or delivered_at


def transition_shipment_status(
    db: Session,
    shipment_id: UUID,
    payload: ShipmentStatusUpdateRequest,
    caller: CallerContext,
) -> ShipmentResponse:
    """Execute a validated, idempotent, auditable Shipment status transition."""
    shipment = _load_shipment_with_access(db, shipment_id, caller)

    if payload.idempotency_key:
        existing_ev = db.execute(
            select(ShipmentTrackingEvent.id).where(
                ShipmentTrackingEvent.shipment_id == shipment.id,
                ShipmentTrackingEvent.idempotency_key == payload.idempotency_key,
            )
        ).first()
        if existing_ev is not None:
            return build_shipment_response(db, shipment)

    if shipment.status in TERMINAL_SHIPMENT_STATUSES:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "TERMINAL_SHIPMENT_STATUS",
            f"Shipment is in terminal status '{shipment.status.value}' and cannot transition to '{payload.target_status.value}'.",
        )

    allowed_party = _SHIPMENT_TRANSITIONS.get((shipment.status, payload.target_status))
    if allowed_party is None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "INVALID_SHIPMENT_TRANSITION",
            f"Transition from '{shipment.status.value}' to '{payload.target_status.value}' is not allowed.",
        )

    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_supplier = caller.organization_id == shipment.supplier_organization_id
    is_buyer = caller.organization_id == shipment.buyer_organization_id

    if not is_admin:
        if allowed_party == "SUPPLIER" and not is_supplier:
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "SUPPLIER_OWNER_REQUIRED",
                f"Only the supplying organization can transition a shipment to '{payload.target_status.value}'.",
            )
        if allowed_party == "BOTH" and not (is_supplier or is_buyer):
            raise AppException(
                status.HTTP_403_FORBIDDEN,
                "SHIPMENT_PARTY_REQUIRED",
                "Only buyer or supplier party on the shipment can perform this action.",
            )

    now = payload.event_timestamp or datetime.now(timezone.utc)
    if payload.carrier_tracking_number is not None:
        shipment.carrier_tracking_number = validate_tracking_reference(payload.carrier_tracking_number)

    if payload.target_status == ShipmentStatus.DISPATCHED:
        _execute_dispatch_in_tx(
            db,
            shipment,
            actor_user_id=caller.user_id,
            actor_org_id=caller.organization_id,
            carrier_tracking_number=shipment.carrier_tracking_number,
            location_text=payload.location_text,
            notes=payload.description,
        )
        db.commit()
        reloaded = _load_shipment_with_access(db, shipment.id, caller)
        return build_shipment_response(db, reloaded)

    prev_status = shipment.status
    po = db.get(PurchaseOrder, shipment.purchase_order_id)

    if payload.target_status == ShipmentStatus.CANCELLED:
        shipment.cancelled_at = now
        shipment.cancellation_reason = payload.description.strip() if payload.description else "Cancelled"
        pre_dispatch = prev_status in {ShipmentStatus.CREATED, ShipmentStatus.READY_FOR_DISPATCH}
        for si in shipment.items:
            po_item = db.get(PurchaseOrderItem, si.purchase_order_item_id)
            if po_item is None:
                continue
            if pre_dispatch:
                po_item.allocated_quantity = max(0, po_item.allocated_quantity - si.shipped_quantity)
                release_reservation_for_cancelled_item(
                    db,
                    po_item=po_item,
                    ship_item=si,
                    actor_user_id=caller.user_id,
                )
            else:
                # Post-dispatch cancellation: NEVER silently restore physical stock unless verified return!
                if payload.confirm_physical_return:
                    restock_verified_return_for_item(
                        db,
                        po_item=po_item,
                        ship_item=si,
                        actor_user_id=caller.user_id,
                        notes="Verified physical return on post-dispatch cancellation.",
                    )
        if po is not None:
            recompute_po_fulfilment_status(db, po)

    elif payload.target_status == ShipmentStatus.RETURNED:
        for si in shipment.items:
            po_item = db.get(PurchaseOrderItem, si.purchase_order_item_id)
            if po_item is not None:
                po_item.returned_quantity += si.shipped_quantity
                if payload.confirm_physical_return:
                    restock_verified_return_for_item(
                        db,
                        po_item=po_item,
                        ship_item=si,
                        actor_user_id=caller.user_id,
                        notes="Verified physical return received into supplier inventory.",
                    )
        if po is not None:
            recompute_po_fulfilment_status(db, po)

    elif payload.target_status == ShipmentStatus.DELIVERED:
        apply_shipment_delivered_sync(db, shipment, now)

    shipment.status = payload.target_status

    adapter = get_carrier_adapter(shipment.carrier_code)
    std_ev = adapter.normalize_manual_update(
        shipment_status=payload.target_status,
        description=payload.description,
        location_text=payload.location_text,
        event_timestamp=now,
        carrier_tracking_number=shipment.carrier_tracking_number,
    )
    db.add(
        ShipmentTrackingEvent(
            shipment_id=shipment.id,
            actor_user_id=caller.user_id,
            event_type=std_ev.event_type,
            status=std_ev.status,
            milestone_code=std_ev.milestone_code,
            description=std_ev.description,
            location_text=std_ev.location_text,
            source=std_ev.source,
            event_timestamp=std_ev.event_timestamp,
            raw_payload=std_ev.raw_payload,
            idempotency_key=payload.idempotency_key,
        )
    )
    milestone_code = STATUS_TO_MILESTONE[payload.target_status]
    db.add(
        ShipmentMilestone(
            shipment_id=shipment.id,
            milestone_code=milestone_code,
            title=f"Shipment {payload.target_status.value.replace('_', ' ').title()}",
            notes=std_ev.description,
            location_text=std_ev.location_text,
            occurred_at=now,
            recorded_by_user_id=caller.user_id,
        )
    )

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=shipment.purchase_order_id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type=f"SHIPMENT_{payload.target_status.value}",
        previous_status=prev_status.value,
        new_status=payload.target_status.value,
        summary=f"Shipment {shipment.shipment_number}: {std_ev.description}",
        metadata={"shipment_id": str(shipment.id)},
    )

    recipient_orgs = []
    if is_supplier and not is_admin:
        recipient_orgs = [shipment.buyer_organization_id]
    elif is_buyer and not is_admin:
        recipient_orgs = [shipment.supplier_organization_id]
    else:
        recipient_orgs = [shipment.buyer_organization_id, shipment.supplier_organization_id]
    if payload.target_status == ShipmentStatus.DELIVERED:
        recipient_orgs = list(dict.fromkeys([shipment.buyer_organization_id, shipment.supplier_organization_id]))

    status_label = payload.target_status.value.replace("_", " ").title()
    for target_org_id in recipient_orgs:
        notify_shipment_event(
            db,
            organization_id=target_org_id,
            shipment_id=shipment.id,
            notification_type=f"SHIPMENT_{payload.target_status.value}",
            title=f"Shipment {shipment.shipment_number}: {status_label}",
            message=std_ev.description,
        )

    db.commit()
    reloaded = _load_shipment_with_access(db, shipment.id, caller)
    return build_shipment_response(db, reloaded)
