"""Helper utilities for organization-scoped logistics notifications with duplicate prevention."""

from __future__ import annotations

from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.notifications.service import create_notification
from app.modules.procurement.models import Notification


def notify_shipment_event(
    db: Session,
    *,
    organization_id: UUID,
    shipment_id: UUID,
    notification_type: str,
    title: str,
    message: str,
    deduplicate: bool = True,
) -> Optional[Notification]:
    """Create a shipment notification for the target org, preventing duplicate alerts for the same milestone."""
    norm_type = notification_type[:40]
    if deduplicate:
        existing = db.execute(
            select(Notification).where(
                Notification.organization_id == organization_id,
                Notification.notification_type == norm_type,
                Notification.reference_type == "SHIPMENT",
                Notification.reference_id == shipment_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing

    return create_notification(
        db,
        organization_id=organization_id,
        notification_type=norm_type,
        title=title,
        message=message,
        reference_type="SHIPMENT",
        reference_id=shipment_id,
    )
