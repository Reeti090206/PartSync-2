"""Extensible carrier tracking adapter architecture and standardized event format (Checkpoint 7.4).

PartSync works offline without paid external courier credentials. When external API credentials
are not configured, registered adapters operate strictly in validated manual-update mode and
NEVER fabricate external GPS coordinates or simulated courier responses.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import status

from app.core.exceptions import AppException
from app.db.enums import ShipmentMilestoneCode, ShipmentStatus

_TRACKING_NUMBER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{2,119}$")

STATUS_TO_MILESTONE: Dict[ShipmentStatus, ShipmentMilestoneCode] = {
    ShipmentStatus.CREATED: ShipmentMilestoneCode.CREATED,
    ShipmentStatus.READY_FOR_DISPATCH: ShipmentMilestoneCode.READY_FOR_DISPATCH,
    ShipmentStatus.DISPATCHED: ShipmentMilestoneCode.DISPATCHED,
    ShipmentStatus.PICKED_UP: ShipmentMilestoneCode.PICKED_UP,
    ShipmentStatus.IN_TRANSIT: ShipmentMilestoneCode.IN_TRANSIT,
    ShipmentStatus.OUT_FOR_DELIVERY: ShipmentMilestoneCode.OUT_FOR_DELIVERY,
    ShipmentStatus.DELIVERED: ShipmentMilestoneCode.DELIVERED,
    ShipmentStatus.DELIVERY_FAILED: ShipmentMilestoneCode.DELIVERY_ATTEMPTED,
    ShipmentStatus.DELAYED: ShipmentMilestoneCode.EXCEPTION,
    ShipmentStatus.CANCELLED: ShipmentMilestoneCode.EXCEPTION,
    ShipmentStatus.LOST: ShipmentMilestoneCode.EXCEPTION,
    ShipmentStatus.RETURNED: ShipmentMilestoneCode.RETURNED,
}


@dataclass(frozen=True)
class StandardTrackingEvent:
    """Normalized carrier-agnostic tracking event emitted by all adapters."""

    event_type: str
    status: ShipmentStatus
    milestone_code: ShipmentMilestoneCode
    description: str
    location_text: Optional[str]
    source: str
    event_timestamp: datetime
    raw_payload: Dict[str, Any] = field(default_factory=dict)


def validate_tracking_reference(value: Optional[str]) -> Optional[str]:
    """Validate optional external carrier tracking number format safely."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not _TRACKING_NUMBER_RE.match(cleaned):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_TRACKING_NUMBER",
            "Tracking number must be 3-120 alphanumeric/._/- characters without spaces or control chars.",
        )
    return cleaned


def validate_carrier_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Sanitize carrier metadata JSON dictionary."""
    if not metadata:
        return {}
    if len(metadata) > 25:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_CARRIER_METADATA",
            "carrier_metadata cannot contain more than 25 keys.",
        )
    cleaned: Dict[str, Any] = {}
    for k, v in metadata.items():
        if not isinstance(k, str) or not k.strip() or len(k) > 64:
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_CARRIER_METADATA",
                "carrier_metadata keys must be non-empty strings up to 64 characters.",
            )
        if v is not None and not isinstance(v, (str, int, float, bool)):
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_CARRIER_METADATA",
                f"carrier_metadata['{k}'] must be a scalar value.",
            )
        cleaned[k.strip()] = v
    return cleaned


class CarrierTrackingAdapter(ABC):
    """Abstract contract for internal and external freight/courier tracking providers."""

    carrier_code: str
    display_name: str
    supports_live_api: bool = False

    @abstractmethod
    def normalize_manual_update(
        self,
        *,
        shipment_status: ShipmentStatus,
        description: Optional[str],
        location_text: Optional[str],
        event_timestamp: Optional[datetime],
        carrier_tracking_number: Optional[str] = None,
    ) -> StandardTrackingEvent:
        """Convert a manual supplier/operator update into a StandardTrackingEvent."""

    def fetch_remote_tracking(self, tracking_number: str) -> List[StandardTrackingEvent]:
        """Pull live carrier telemetry if configured; raises cleanly when offline."""
        raise AppException(
            status.HTTP_501_NOT_IMPLEMENTED,
            "CARRIER_LIVE_API_NOT_CONFIGURED",
            f"Live API integration is not configured for carrier '{self.carrier_code}'; use manual tracking updates.",
        )


class InternalCarrierAdapter(CarrierTrackingAdapter):
    """Default adapter for supplier-managed fleet and PartSync internal tracking numbers."""

    carrier_code = "INTERNAL"
    display_name = "PartSync Internal / Supplier Fleet"
    supports_live_api = False

    def normalize_manual_update(
        self,
        *,
        shipment_status: ShipmentStatus,
        description: Optional[str],
        location_text: Optional[str],
        event_timestamp: Optional[datetime],
        carrier_tracking_number: Optional[str] = None,
    ) -> StandardTrackingEvent:
        ts = event_timestamp or datetime.now(timezone.utc)
        milestone = STATUS_TO_MILESTONE[shipment_status]
        desc = (
            description.strip()
            if description and description.strip()
            else f"Shipment status updated to {shipment_status.value}."
        )
        return StandardTrackingEvent(
            event_type=f"SHIPMENT_{shipment_status.value}",
            status=shipment_status,
            milestone_code=milestone,
            description=desc,
            location_text=location_text.strip() if location_text else None,
            source="SUPPLIER_MANUAL",
            event_timestamp=ts,
            raw_payload={
                "adapter": self.carrier_code,
                "carrier_tracking_number": validate_tracking_reference(carrier_tracking_number),
            },
        )


class ManualExternalCarrierAdapter(CarrierTrackingAdapter):
    """Adapter for external couriers operated via manual AWB / waybill updates."""

    supports_live_api = False

    def __init__(self, carrier_code: str, display_name: str) -> None:
        self.carrier_code = carrier_code.upper()
        self.display_name = display_name

    def normalize_manual_update(
        self,
        *,
        shipment_status: ShipmentStatus,
        description: Optional[str],
        location_text: Optional[str],
        event_timestamp: Optional[datetime],
        carrier_tracking_number: Optional[str] = None,
    ) -> StandardTrackingEvent:
        ts = event_timestamp or datetime.now(timezone.utc)
        milestone = STATUS_TO_MILESTONE[shipment_status]
        validated_awb = validate_tracking_reference(carrier_tracking_number)
        desc = (
            description.strip()
            if description and description.strip()
            else f"{self.display_name}: status updated to {shipment_status.value}."
        )
        return StandardTrackingEvent(
            event_type=f"CARRIER_{shipment_status.value}",
            status=shipment_status,
            milestone_code=milestone,
            description=desc,
            location_text=location_text.strip() if location_text else None,
            source=f"CARRIER_MANUAL:{self.carrier_code}",
            event_timestamp=ts,
            raw_payload={
                "adapter": self.carrier_code,
                "carrier_name": self.display_name,
                "carrier_tracking_number": validated_awb,
            },
        )


_CARRIER_REGISTRY: Dict[str, CarrierTrackingAdapter] = {}


def register_carrier_adapter(adapter: CarrierTrackingAdapter) -> None:
    """Register a carrier adapter by uppercase carrier_code."""
    _CARRIER_REGISTRY[adapter.carrier_code.upper()] = adapter


def get_carrier_adapter(carrier_code: Optional[str]) -> CarrierTrackingAdapter:
    """Resolve registered carrier adapter; falls back cleanly to ManualExternalCarrierAdapter for custom codes."""
    code = (carrier_code or "INTERNAL").strip().upper()
    if code in _CARRIER_REGISTRY:
        return _CARRIER_REGISTRY[code]
    return ManualExternalCarrierAdapter(code, f"External Carrier ({code})")


def list_registered_carriers() -> List[Dict[str, Any]]:
    """Return metadata for registered carrier adapters without exposing any credentials."""
    return [
        {
            "carrier_code": adapter.carrier_code,
            "display_name": adapter.display_name,
            "supports_live_api": adapter.supports_live_api,
            "mode": "LIVE_API" if adapter.supports_live_api else "MANUAL_TRACKING",
        }
        for adapter in sorted(_CARRIER_REGISTRY.values(), key=lambda a: a.carrier_code)
    ]


register_carrier_adapter(InternalCarrierAdapter())
register_carrier_adapter(ManualExternalCarrierAdapter("BLUEDART", "Blue Dart Freight / Express"))
register_carrier_adapter(ManualExternalCarrierAdapter("DELHIVERY", "Delhivery Freight"))
register_carrier_adapter(ManualExternalCarrierAdapter("DTDC", "DTDC Cargo"))
register_carrier_adapter(ManualExternalCarrierAdapter("FEDEX", "FedEx Express"))
register_carrier_adapter(ManualExternalCarrierAdapter("CUSTOM", "Custom Third-Party Transporter"))
