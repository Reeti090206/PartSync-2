from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.db.enums import OrgType, VerificationStatus


class SupplierStatistics(BaseModel):
    """Public operational summary computed strictly from verified active inventory."""

    active_verified_listings: int = 0
    total_free_units: int = 0
    distinct_verified_parts: int = 0
    last_inventory_updated_at: Optional[datetime] = None


class SupplierResponseMetrics(BaseModel):
    """Empirical RFQ/quotation response metrics derived strictly from actual procurement records."""

    rfqs_received: int = 0
    quotations_submitted: int = 0
    response_rate: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    avg_response_hours: Optional[float] = Field(default=None, ge=0.0)


class SupplierProfilePublic(BaseModel):
    """Public verified supplier profile. Never exposes private street address or internal contacts."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    org_type: OrgType
    verification_status: VerificationStatus
    is_discoverable: bool
    public_description: Optional[str] = None
    supplier_categories: List[str] = Field(default_factory=list)
    supported_manufacturers: List[str] = Field(default_factory=list)
    city: str
    state: str
    country: str
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    coordinates_hidden: bool = False
    distance_km: Optional[float] = None
    public_contact_email: Optional[str] = None
    public_contact_phone: Optional[str] = None
    statistics: SupplierStatistics = Field(default_factory=SupplierStatistics)
    response_metrics: Optional[SupplierResponseMetrics] = None
    is_synthetic: bool = False


class SupplierProfileSelfResponse(SupplierProfilePublic):
    """Authenticated supplier organization's own profile & privacy settings."""

    hide_exact_coordinates: bool
    show_public_contact: bool
    actual_latitude: float
    actual_longitude: float
    updated_at: datetime


class SupplierProfileUpdateRequest(BaseModel):
    """Permitted profile and privacy updates for a supplier's own organization."""

    is_discoverable: Optional[bool] = None
    public_description: Optional[str] = Field(default=None, max_length=2000)
    supplier_categories: Optional[List[str]] = Field(default=None, max_length=25)
    supported_manufacturers: Optional[List[str]] = Field(default=None, max_length=50)
    hide_exact_coordinates: Optional[bool] = None
    show_public_contact: Optional[bool] = None
    public_contact_email: Optional[EmailStr] = None
    public_contact_phone: Optional[str] = Field(default=None, max_length=50)


class SupplierDiscoveryResponse(BaseModel):
    """Paginated response for supplier directory and nearby discovery."""

    items: List[SupplierProfilePublic]
    total: int
    page: int
    page_size: int
    total_pages: int
    applied_filters: dict = Field(default_factory=dict)
