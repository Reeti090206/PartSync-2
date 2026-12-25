"""Central ORM model registry for Alembic autogenerate and mapper initialization."""

from app.db.base import Base
from app.modules.auth.models import User
from app.modules.blind_discovery.models import BlindDiscoveryMatch, BlindOffer, BlindRequest
from app.modules.imports.models import InventoryImport, InventoryImportRow
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part, PartAlias
from app.modules.organizations.models import Organization, VerificationLog
from app.modules.procurement.models import (
    Notification,
    PartRequest,
    Reservation,
    SupplierOffer,
    Transaction,
)
from app.modules.logistics.models import (
    DeliveryConfirmation,
    DeliveryException,
    InventoryFulfilmentMovement,
    Shipment,
    ShipmentItem,
    ShipmentMilestone,
    ShipmentTrackingEvent,
)
from app.modules.procurement_network.models import (
    ProcurementEvent,
    PurchaseOrder,
    PurchaseOrderItem,
    Quotation,
    QuotationVersion,
    RFQ,
    RFQTarget,
)

__all__ = [
    "Base",
    "Organization",
    "VerificationLog",
    "User",
    "Part",
    "PartAlias",
    "Inventory",
    "InventoryImport",
    "InventoryImportRow",
    "PartRequest",
    "SupplierOffer",
    "Reservation",
    "Transaction",
    "Notification",
    "RFQ",
    "RFQTarget",
    "ProcurementEvent",
    "Quotation",
    "QuotationVersion",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "Shipment",
    "ShipmentItem",
    "ShipmentTrackingEvent",
    "ShipmentMilestone",
    "DeliveryConfirmation",
    "DeliveryException",
    "InventoryFulfilmentMovement",
    "BlindDiscoveryMatch",
    "BlindRequest",
    "BlindOffer",
]
