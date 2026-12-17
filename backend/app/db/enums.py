from enum import Enum


class OrgType(str, Enum):
    FACTORY = "FACTORY"
    SUPPLIER = "SUPPLIER"
    REPAIR_SHOP = "REPAIR_SHOP"
    ADMIN = "ADMIN"


class VerificationStatus(str, Enum):
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    SUSPENDED = "SUSPENDED"


class UserRole(str, Enum):
    ORG_USER = "ORG_USER"
    ORG_ADMIN = "ORG_ADMIN"
    NETWORK_ADMIN = "NETWORK_ADMIN"


class PartCondition(str, Enum):
    NEW = "NEW"
    REFURBISHED = "REFURBISHED"
    SURPLUS_UNUSED = "SURPLUS_UNUSED"
    USED_TESTED = "USED_TESTED"


class InventoryVerificationStatus(str, Enum):
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    FLAGGED = "FLAGGED"


class ImportFileType(str, Enum):
    CSV = "CSV"
    XLSX = "XLSX"


class ImportStatus(str, Enum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_ERRORS = "COMPLETED_WITH_ERRORS"
    FAILED = "FAILED"


class AliasSourceType(str, Enum):
    IMPORT = "IMPORT"
    MANUAL = "MANUAL"
    SYSTEM = "SYSTEM"


class RequestUrgency(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RequestStatus(str, Enum):
    OPEN = "OPEN"
    PARTIALLY_FULFILLED = "PARTIALLY_FULFILLED"
    FULFILLED = "FULFILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class OfferStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class ReservationStatus(str, Enum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    RELEASED = "RELEASED"
    CANCELLED = "CANCELLED"


class TransactionEventType(str, Enum):
    RESERVATION_CREATED = "RESERVATION_CREATED"
    STOCK_DISPATCHED = "STOCK_DISPATCHED"
    FULFILLMENT_COMPLETED = "FULFILLMENT_COMPLETED"
    RESERVATION_RELEASED = "RESERVATION_RELEASED"
    RESERVATION_CANCELLED = "RESERVATION_CANCELLED"
