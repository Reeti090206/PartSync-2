"""Immutable procurement audit event helper."""

from __future__ import annotations

from typing import Any, Dict, Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.procurement_network.models import ProcurementEvent


def record_procurement_event(
    db: Session,
    *,
    entity_type: str,
    entity_id: UUID,
    organization_id: Optional[UUID],
    actor_user_id: Optional[UUID],
    event_type: str,
    summary: str,
    previous_status: Optional[str] = None,
    new_status: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> ProcurementEvent:
    """Append an immutable procurement audit log entry."""
    ev = ProcurementEvent(
        entity_type=entity_type,
        entity_id=entity_id,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        previous_status=previous_status,
        new_status=new_status,
        summary=summary,
        metadata_json=metadata or {},
    )
    db.add(ev)
    return ev
