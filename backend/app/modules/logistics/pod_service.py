"""Delivery milestone retrieval and auditable Proof-of-Delivery (POD) confirmation (Checkpoint 7.6)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import status
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.db.enums import ShipmentMilestoneCode, ShipmentStatus, UserRole
from app.modules.logistics.lifecycle import apply_shipment_delivered_sync
from app.modules.logistics.models import (
    DeliveryConfirmation,
    ShipmentMilestone,
    ShipmentTrackingEvent,
)
from app.modules.logistics.notification_helpers import notify_shipment_event
from app.modules.logistics.schemas import (
    DeliveryConfirmRequest,
    DeliveryConfirmationResponse,
    ShipmentMilestoneResponse,
    ShipmentResponse,
)
from app.modules.logistics.shipment_service import (
    _load_shipment_with_access,
    build_shipment_response,
)
from app.modules.organizations.dependencies import CallerContext
from app.modules.procurement_network.events import record_procurement_event

_SAFE_STORAGE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{1,499}$")

_POD_ELIGIBLE_SHIPMENT_STATUSES = {
    ShipmentStatus.IN_TRANSIT,
    ShipmentStatus.OUT_FOR_DELIVERY,
    ShipmentStatus.DELAYED,
    ShipmentStatus.DELIVERY_FAILED,
    ShipmentStatus.DELIVERED,
}


def _validate_proof_storage_key(key: Optional[str]) -> Optional[str]:
    if key is None:
        return None
    cleaned = key.strip()
    if not cleaned:
        return None
    if ".." in cleaned or "://" in cleaned or not _SAFE_STORAGE_KEY_RE.match(cleaned):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_PROOF_STORAGE_KEY",
            "proof_storage_key must be a safe internal storage object key without '..' or URL schemes.",
        )
    return cleaned


def list_shipment_milestones(
    db: Session,
    shipment_id: UUID,
    caller: CallerContext,
) -> List[ShipmentMilestoneResponse]:
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    return [ShipmentMilestoneResponse.model_validate(m) for m in shipment.milestones]


def get_delivery_confirmation(
    db: Session,
    shipment_id: UUID,
    caller: CallerContext,
) -> DeliveryConfirmationResponse:
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    if shipment.delivery_confirmation is None:
        raise AppException(
            status.HTTP_404_NOT_FOUND,
            "POD_NOT_FOUND",
            "Proof of delivery has not been confirmed for this shipment yet.",
        )
    pod = shipment.delivery_confirmation
    return DeliveryConfirmationResponse(
        id=pod.id,
        shipment_id=pod.shipment_id,
        confirmed_by_user_id=pod.confirmed_by_user_id,
        confirmed_by_org_id=pod.confirmed_by_org_id,
        recipient_name=pod.recipient_name,
        confirmed_at=pod.confirmed_at,
        delivery_notes=pod.delivery_notes,
        proof_reference=pod.proof_reference,
        has_proof_document=bool(pod.proof_storage_key),
        confirmation_source=pod.confirmation_source,
        verified_condition=pod.verified_condition,
        created_at=pod.created_at,
    )


def confirm_delivery(
    db: Session,
    shipment_id: UUID,
    payload: DeliveryConfirmRequest,
    caller: CallerContext,
) -> ShipmentResponse:
    """Record buyer Proof of Delivery distinctly from ordinary carrier tracking events."""
    shipment = _load_shipment_with_access(db, shipment_id, caller)
    if caller.role != UserRole.NETWORK_ADMIN and caller.organization_id != shipment.buyer_organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "BUYER_REQUIRED_FOR_POD",
            "Only the receiving buyer organization can confirm Proof of Delivery.",
        )

    if shipment.delivery_confirmation is not None:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "POD_ALREADY_RECORDED",
            "Proof of delivery has already been recorded for this shipment.",
        )

    if shipment.status not in _POD_ELIGIBLE_SHIPMENT_STATUSES:
        raise AppException(
            status.HTTP_409_CONFLICT,
            "SHIPMENT_NOT_ELIGIBLE_FOR_POD",
            f"Cannot confirm delivery while shipment status is '{shipment.status.value}'.",
        )

    validated_key = _validate_proof_storage_key(payload.proof_storage_key)
    confirmed_at = payload.confirmed_at or datetime.now(timezone.utc)
    prev_status = shipment.status

    pod = DeliveryConfirmation(
        shipment_id=shipment.id,
        confirmed_by_user_id=caller.user_id,
        confirmed_by_org_id=caller.organization_id,
        recipient_name=payload.recipient_name.strip(),
        confirmed_at=confirmed_at,
        delivery_notes=payload.delivery_notes.strip() if payload.delivery_notes else None,
        proof_reference=payload.proof_reference.strip() if payload.proof_reference else None,
        proof_storage_key=validated_key,
        confirmation_source="BUYER_RECEIPT",
        verified_condition=payload.verified_condition,
        audit_metadata={
            "prior_shipment_status": prev_status.value,
            "has_proof_document": bool(validated_key),
        },
    )
    db.add(pod)

    if shipment.status != ShipmentStatus.DELIVERED:
        shipment.status = ShipmentStatus.DELIVERED
        apply_shipment_delivered_sync(db, shipment, confirmed_at)

    db.add(
        ShipmentTrackingEvent(
            shipment_id=shipment.id,
            actor_user_id=caller.user_id,
            event_type="POD_CONFIRMED",
            status=ShipmentStatus.DELIVERED,
            milestone_code=ShipmentMilestoneCode.DELIVERED,
            description=f"Proof of Delivery confirmed by {payload.recipient_name.strip()}.",
            location_text=shipment.destination_city,
            source="BUYER_POD",
            event_timestamp=confirmed_at,
        )
    )
    db.add(
        ShipmentMilestone(
            shipment_id=shipment.id,
            milestone_code=ShipmentMilestoneCode.DELIVERED,
            title="Delivery Confirmed (POD)",
            notes=f"Recipient: {payload.recipient_name.strip()}",
            location_text=shipment.destination_city,
            occurred_at=confirmed_at,
            recorded_by_user_id=caller.user_id,
        )
    )

    record_procurement_event(
        db,
        entity_type="PURCHASE_ORDER",
        entity_id=shipment.purchase_order_id,
        organization_id=caller.organization_id,
        actor_user_id=caller.user_id,
        event_type="SHIPMENT_POD_CONFIRMED",
        previous_status=prev_status.value,
        new_status=ShipmentStatus.DELIVERED.value,
        summary=f"Proof of Delivery recorded for {shipment.shipment_number} (Recipient: {payload.recipient_name.strip()}).",
        metadata={"shipment_id": str(shipment.id), "verified_condition": payload.verified_condition},
    )
    notify_shipment_event(
        db,
        organization_id=shipment.supplier_organization_id,
        shipment_id=shipment.id,
        notification_type="SHIPMENT_POD_CONFIRMED",
        title=f"Delivery Confirmed for {shipment.shipment_number}",
        message=f"Buyer confirmed Proof of Delivery (Recipient: {payload.recipient_name.strip()}) for shipment {shipment.shipment_number}.",
    )
    notify_shipment_event(
        db,
        organization_id=shipment.buyer_organization_id,
        shipment_id=shipment.id,
        notification_type="SHIPMENT_DELIVERED",
        title=f"Shipment {shipment.shipment_number} Delivered",
        message=f"Delivery confirmed for shipment {shipment.shipment_number} (Recipient: {payload.recipient_name.strip()}).",
    )

    db.commit()
    reloaded = _load_shipment_with_access(db, shipment.id, caller)
    return build_shipment_response(db, reloaded)
