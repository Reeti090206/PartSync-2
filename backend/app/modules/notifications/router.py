from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.models import User
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    ExpiryCheckResponse,
    MarkAllReadResponse,
    NotificationListResponse,
    NotificationResponse,
)
from app.modules.organizations.dependencies import CallerContext

router = APIRouter(tags=["Notifications"])


def _require_caller(current_user: User = Depends(get_current_user)) -> CallerContext:
    return CallerContext(
        role=current_user.role,
        organization_id=current_user.organization_id,
        user_id=current_user.id,
    )


@router.get(
    "/api/v1/notifications",
    response_model=NotificationListResponse,
    summary="List organization-scoped in-app procurement notifications",
)
@router.get(
    "/api/notifications",
    response_model=NotificationListResponse,
    include_in_schema=False,
)
def list_notifications(
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> NotificationListResponse:
    return service.list_notifications(
        db, caller, unread_only=unread_only, page=page, page_size=page_size
    )


@router.patch(
    "/api/v1/notifications/{notification_id}/read",
    response_model=NotificationResponse,
    summary="Mark a specific notification as read",
)
@router.patch(
    "/api/notifications/{notification_id}/read",
    response_model=NotificationResponse,
    include_in_schema=False,
)
def mark_read(
    notification_id: UUID,
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> NotificationResponse:
    return service.mark_notification_read(db, notification_id, caller)


@router.post(
    "/api/v1/notifications/read-all",
    response_model=MarkAllReadResponse,
    summary="Mark all visible notifications as read",
)
@router.post(
    "/api/notifications/read-all",
    response_model=MarkAllReadResponse,
    include_in_schema=False,
)
def mark_all_read(
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> MarkAllReadResponse:
    return service.mark_all_notifications_read(db, caller)


@router.post(
    "/api/v1/notifications/check-expiring-quotes",
    response_model=ExpiryCheckResponse,
    summary="Check pending quotations nearing expiry or expired and generate deduplicated alerts",
)
def check_expiring_quotes(
    within_hours: int = Query(default=48, ge=1, le=720),
    db: Session = Depends(get_db),
    caller: CallerContext = Depends(_require_caller),
) -> ExpiryCheckResponse:
    return service.check_and_notify_expiring_quotations(db, caller, within_hours=within_hours)
