"""Delivery exception reporting, investigation, resolution, and authorization (Checkpoint 7.8)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import (
    DeliveryExceptionStatus,
    DeliveryExceptionType,
    ShipmentMilestoneCode,
    ShipmentStatus,
    UserRole,
)
from app.modules.logistics.lifecycle import _SHIPMENT_TRANSITIONS
from app.modules.logistics.models import (
    DeliveryException,
    Shipment,
    ShipmentMilestone,
    ShipmentTrackingEvent,
)
from app.modules.logistics.schemas import (
    DeliveryExceptionCreateRequest,
    DeliveryExceptionResolveRequest,
    DeliveryExceptionResponse,
    ShipmentResponse,
)
from app.modules.logistics.shipment_service import (
    _load_shipment_with_access,
    build_shipment_response,
)
from app.modules.notifications.service import create_notification
from app.modules.organizations.dependencies import CallerContext
from app.modules.procurement_network.events import record_procurement_event

_EXCEPTION_TO_SHIPMENT_STATUS = {
    DeliveryExceptionType.DELAYED: ShipmentStatus.DELAYED,
    DeliveryExceptionType.FAILED_ATTEMPT: ShipmentStatus.DELIVERY_FAILED,
    DeliveryExceptionType.LOST: ShipmentStatus.LOST,
    DeliveryExceptionType.CANCELLED: ShipmentStatus.CANCELLED,
    DeliveryExceptionType.RETURNED: ShipmentStatus.RETURNED,
}


def report_delivery_exception(
    db: Session,
    shipment_id: UUID,
    payload: DeliveryExceptionCreateRequest,
    caller: CallerContext,
) -> ShipmentResponse:
    """Record a delivery exception with history, milestone, optional status update, and notification."""
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    is_admin = caller.role == UserRole.NETWORK_ADMIN
    is_supplier = caller.organization_id == shipment.supplier_organization_id

    target_ship_status: Optional[ShipmentStatus] = None
    if payload.update_shipment_status:
        target_ship_status = _EXCEPTION_TO_SHIPMENT_STATUS.get(payload.exception_type)
        if target_ship_status is not None and not is_admin:
            allowed_party = _SHIPMENT_TRANSITIONS.get((shipment.status, target_ship_status))
            if allowed_party is None and payload.exception_type in {
                DeliveryExceptionType.CANCELLED,
                DeliveryExceptionType.LOST,
            }:
                raise AppException(
                    status.HTTP_409_CONFLICT,
                    "INVALID_SHIPMENT_TRANSITION",
                    f"Cannot transition shipment from '{shipment.status.value}' to '{target_ship_status.value}'.",
                )
            if allowed_party == "SUPPLIER" and not is_supplier:
                if payload.exception_type == DeliveryExceptionType.CANCELLED:
                    raise AppException(
                        status.HTTP_403_FORBIDDEN,
                        "UNAUTHORIZED_SHIPMENT_CANCELLATION",
                        "Buyers cannot cancel a supplier shipment via exception reporting.",
                    )
                target_ship_status = None

    now = datetime.now(timezone.utc)
    exc = DeliveryException(
        shipment_id=shipment.id,
        exception_type=payload.exception_type,
        severity=payload.severity,
        description=payload.description.strip(),
        reported_by_org_id=caller.organization_id,
        reported_by_user_id=caller.user_id,
        status=DeliveryExceptionStatus.OPEN,
    )
    db.add(exc)

    prev_ship_status = shipment.status
    applied_status = shipment.status
    if target_ship_status is not None and _SHIPMENT_TRANSITIONS.get((shipment.status, target_ship_status)) is not None:
        shipment.status = target_ship_status
        applied_status = target_ship_status
        if target_ship_status == ShipmentStatus.CANCELLED:
            shipment.cancelled_at = now
            shipment.cancellation_reason = payload.description.strip()

    db.add(
        ShipmentTrackingEvent(
            shipment_id=shipment.id,
            actor_user_id=caller.user_id,
            event_type=f"EXCEPTION_{payload.exception_type.value}",
            status=applied_status,
            milestone_code=ShipmentMilestoneCode.EXCEPTION,
            description=f"[{payload.severity}] {payload.exception_type.value}: {payload.description.strip()}",
            location_text=None,
            source="EXCEPTION_REPORT",
            event_timestamp=now,
        )
    )
    db.add(
        ShipmentMilestone(
            shipment_id=shipment.id,
            milestone_code=ShipmentMilestoneCode.EXCEPTION,
            title=f"Exception: {payload.exception_type.value.replace('_', ' ').title()}",
            notes=payload.description.strip(),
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
        event_type=f"SHIPMENT_EXCEPTION_{payload.exception_type.value}",
        previous_status=prev_ship_status.value,
        new_status=applied_status.value,
        summary=f"Exception reported on {shipment.shipment_number}: {payload.exception_type.value} ({payload.description.strip()}).",
    )

    counterparty_org_id = (
        shipment.buyer_organization_id
        if caller.organization_id == shipment.supplier_organization_id
        else shipment.supplier_organization_id
    )
    create_notification(
        db,
        organization_id=counterparty_org_id,
        notification_type="DELIVERY_EXCEPTION_REPORTED",
        title=f"Delivery exception on {shipment.shipment_number}",
        message=f"{payload.exception_type.value} ({payload.severity}): {payload.description.strip()}",
        reference_type="SHIPMENT",
        reference_id=shipment.id,
    )

    db.commit()
    reloaded = _load_shipment_with_access(db, shipment.id, caller)
    return build_shipment_response(db, reloaded)


def list_shipment_exceptions(
    db: Session,
    shipment_id: UUID,
    caller: CallerContext,
) -> List[DeliveryExceptionResponse]:
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    return [DeliveryExceptionResponse.model_validate(ex) for ex in shipment.exceptions]


def resolve_delivery_exception(
    db: Session,
    shipment_id: UUID,
    exception_id: UUID,
    payload: DeliveryExceptionResolveRequest,
    caller: CallerContext,
) -> DeliveryExceptionResponse:
    """Update exception investigation/resolution notes cleanly with audit history."""
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    exc = db.execute(
        select(DeliveryException).where(
            DeliveryException.id == exception_id,
            DeliveryException.shipment_id == shipment.id,
        )
    ).scalar_one_or_none()
    if exc is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "EXCEPTION_NOT_FOUND", "Delivery exception not found.")

    if exc.status == DeliveryExceptionStatus.CLOSED and payload.status != DeliveryExceptionStatus.CLOSED:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "EXCEPTION_CLOSED",
            "Closed delivery exceptions cannot be reopened arbitrarily.",
        )

    now = datetime.now(timezone.utc)
    exc.status = payload.status
    exc.resolution_notes = payload.resolution_notes.strip()
    if payload.status in {DeliveryExceptionStatus.RESOLVED, DeliveryExceptionStatus.CLOSED}:
        exc.resolved_by_user_id = caller.user_id
        exc.resolved_at = now

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=shipment.purchase_order_id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type=f"SHIPMENT_EXCEPTION_{payload.status.value}",
        previous_status=None,
        new_status=payload.status.value,
        summary=f"Exception on {shipment.shipment_number} updated to {payload.status.value}: {payload.resolution_notes.strip()}",
        metadata={"exception_id": str(exc.id)},
    )

    counterparty_org_id = (
        shipment.buyer_organization_id
        if caller.organization_id == shipment.supplier_organization_id
        else shipment.supplier_organization_id
    )
    create_notification(
        db,
        organization_id=counterparty_org_id,
        notification_type="DELIVERY_EXCEPTION_UPDATED",
        title=f"Exception {payload.status.value.lower()} on {shipment.shipment_number}",
        message=payload.resolution_notes.strip(),
        reference_type="SHIPMENT",
        reference_id=shipment.id,
    )

    db.commit()
    db.refresh(exc)
    return DeliveryExceptionResponse.model_validate(exc)
