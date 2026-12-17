from datetime import datetime
from typing import TYPE_CHECKING, List, Optional
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.enums import UserRole

if TYPE_CHECKING:
    from app.modules.imports.models import InventoryImport
    from app.modules.organizations.models import Organization, VerificationLog
    from app.modules.procurement.models import Notification, PartRequest, SupplierOffer, Transaction


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Application user belonging to an organization."""

    __tablename__ = "users"
    __table_args__ = (Index("idx_users_org_id", "organization_id"),)

    organization_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        SAEnum(UserRole, name="user_role_enum", native_enum=False, length=30),
        nullable=False,
        default=UserRole.ORG_USER,
        server_default=UserRole.ORG_USER.value,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization: Mapped["Organization"] = relationship(back_populates="users")
    uploaded_imports: Mapped[List["InventoryImport"]] = relationship(
        foreign_keys="InventoryImport.uploaded_by", back_populates="uploader"
    )
    created_requests: Mapped[List["PartRequest"]] = relationship(back_populates="creator")
    submitted_offers: Mapped[List["SupplierOffer"]] = relationship(back_populates="submitter")
    transactions: Mapped[List["Transaction"]] = relationship(back_populates="actor_user")
    verification_actions: Mapped[List["VerificationLog"]] = relationship(back_populates="admin_user")
    notifications: Mapped[List["Notification"]] = relationship(back_populates="user")
