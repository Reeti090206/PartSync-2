"""In-app procurement notification creation, isolation, read management, and expiry alerts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import status
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import AppException
from app.db.enums import QuotationStatus
from app.modules.organizations.dependencies import CallerContext
from app.modules.procurement.models import Notification
from app.modules.procurement_network.models import Quotation, RFQ
from app.modules.notifications.schemas import (
    ExpiryCheckResponse,
    MarkAllReadResponse,
    NotificationListResponse,
    NotificationResponse,
)


def create_notification(
    db: Session,
    *,
    organization_id: UUID,
    notification_type: str,
    title: str,
    message: str,
    reference_type: Optional[str] = None,
    reference_id: Optional[UUID] = None,
    user_id: Optional[UUID] = None,
) -> Notification:
    """Create an organization-scoped in-app notification using the existing Notification model."""
    item = Notification(
        organization_id=organization_id,
        user_id=user_id,
        notification_type=notification_type[:40],
        title=title[:200],
        message=message,
        reference_type=reference_type[:40] if reference_type else None,
        reference_id=reference_id,
        is_read=False,
        created_at=datetime.now(timezone.utc),
    )
    db.add(item)
    return item


def list_notifications(
    db: Session,
    caller: CallerContext,
    *,
    unread_only: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> NotificationListResponse:
    """Return notifications belonging strictly to caller's organization (and user/org-wide scope)."""
    base_scope = [
        Notification.organization_id == caller.organization_id,
        or_(Notification.user_id.is_(None), Notification.user_id == caller.user_id),
    ]
    unread_count = int(
        db.execute(
            select(func.count(Notification.id)).where(*base_scope, Notification.is_read.is_(False))
        ).scalar_one()
        or 0
    )

    filters = list(base_scope)
    if unread_only:
        filters.append(Notification.is_read.is_(False))

    stmt = (
        select(Notification)
        .where(*filters)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
    )
    all_rows = list(db.execute(stmt).scalars().all())
    total_items = len(all_rows)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    start = (page - 1) * page_size
    return NotificationListResponse(
        items=[NotificationResponse.model_validate(n) for n in all_rows[start : start + page_size]],
        unread_count=unread_count,
        total=total_items,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def mark_notification_read(
    db: Session,
    notification_id: UUID,
    caller: CallerContext,
) -> NotificationResponse:
    """Mark one notification read, enforcing organization ownership."""
    notif = db.get(Notification, notification_id)
    if notif is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "NOTIFICATION_NOT_FOUND", "Notification not found.")
    if notif.organization_id != caller.organization_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "NOTIFICATION_ACCESS_DENIED",
            "Cannot modify notifications belonging to another organization.",
        )
    if notif.user_id is not None and notif.user_id != caller.user_id:
        raise AppException(
            status.HTTP_403_FORBIDDEN,
            "NOTIFICATION_ACCESS_DENIED",
            "Cannot modify a user-targeted notification belonging to another user.",
        )
    notif.is_read = True
    db.commit()
    db.refresh(notif)
    return NotificationResponse.model_validate(notif)


def mark_all_notifications_read(db: Session, caller: CallerContext) -> MarkAllReadResponse:
    """Mark all visible notifications for the caller's organization/user as read."""
    result = db.execute(
        update(Notification)
        .where(
            Notification.organization_id == caller.organization_id,
            or_(Notification.user_id.is_(None), Notification.user_id == caller.user_id),
            Notification.is_read.is_(False),
        )
        .values(is_read=True)
    )
    db.commit()
    return MarkAllReadResponse(updated_count=int(result.rowcount or 0))


def check_and_notify_expiring_quotations(
    db: Session,
    caller: CallerContext,
    *,
    within_hours: int = 48,
) -> ExpiryCheckResponse:
    """Inspect active PENDING quotes tied to caller's org and emit deduplicated expiry alerts."""
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(hours=within_hours)

    quotes = list(
        db.execute(
            select(Quotation)
            .join(RFQ, RFQ.id == Quotation.rfq_id)
            .options(selectinload(Quotation.rfq))
            .where(
                Quotation.status == QuotationStatus.PENDING,
                or_(
                    Quotation.supplier_organization_id == caller.organization_id,
                    RFQ.buyer_organization_id == caller.organization_id,
                ),
            )
        )
        .scalars()
        .all()
    )

    alerts_created = 0
    for q in quotes:
        vu = q.valid_until if q.valid_until.tzinfo else q.valid_until.replace(tzinfo=timezone.utc)
        if vu <= now:
            notif_type = "QUOTATION_EXPIRED"
            title = f"Quotation {q.quotation_number} expired"
            msg = f"Quotation {q.quotation_number} for RFQ {q.rfq.rfq_number if q.rfq else ''} has expired."
        elif vu <= cutoff:
            notif_type = "QUOTATION_EXPIRING_SOON"
            title = f"Quotation {q.quotation_number} expiring soon"
            msg = f"Quotation {q.quotation_number} expires within {within_hours} hours."
        else:
            continue

        # Deduplicate per (organization_id, notification_type, reference_id)
        existing = db.execute(
            select(Notification.id).where(
                Notification.organization_id == caller.organization_id,
                Notification.notification_type == notif_type,
                Notification.reference_id == q.id,
            )
        ).first()
        if existing is None:
            create_notification(
                db,
                organization_id=caller.organization_id,
                notification_type=notif_type,
                title=title,
                message=msg,
                reference_type="QUOTATION",
                reference_id=q.id,
            )
            alerts_created += 1

    if alerts_created:
        db.commit()
    return ExpiryCheckResponse(alerts_created=alerts_created)
