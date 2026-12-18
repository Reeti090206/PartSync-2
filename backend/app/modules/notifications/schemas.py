from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class NotificationResponse(BaseModel):
    """Organization-scoped in-app procurement notification."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    user_id: Optional[UUID] = None
    notification_type: str
    title: str
    message: str
    reference_type: Optional[str] = None
    reference_id: Optional[UUID] = None
    is_read: bool
    created_at: datetime


class NotificationListResponse(BaseModel):
    """Paginated notification inbox with unread count."""

    items: List[NotificationResponse]
    unread_count: int
    total: int
    page: int
    page_size: int
    total_pages: int


class MarkAllReadResponse(BaseModel):
    updated_count: int


class ExpiryCheckResponse(BaseModel):
    alerts_created: int
