"""Central ORM model registry for Alembic autogenerate and mapper initialization."""

from app.db.base import Base
from app.modules.auth.models import User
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
from app.modules.procurement_network.models import (
    ProcurementEvent,
    PurchaseOrder,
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
]
