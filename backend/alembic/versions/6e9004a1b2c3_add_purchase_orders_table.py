"""add_purchase_orders_table

Revision ID: 6e9004a1b2c3
Revises: 6d7003a1b2c3
Create Date: 2026-12-18 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "6e9004a1b2c3"
down_revision: Union[str, Sequence[str], None] = "6d7003a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create purchase_orders table."""
    op.create_table(
        "purchase_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("order_number", sa.String(length=40), nullable=False),
        sa.Column("buyer_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rfq_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("quotation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("part_number_snapshot", sa.String(length=120), nullable=True),
        sa.Column("part_name_snapshot", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit", sa.String(length=30), nullable=False, server_default="units"),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("condition", sa.String(length=30), nullable=False, server_default="NEW"),
        sa.Column("delivery_city", sa.String(length=100), nullable=True),
        sa.Column("delivery_state", sa.String(length=100), nullable=True),
        sa.Column("delivery_country", sa.String(length=100), nullable=True),
        sa.Column("delivery_address", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("carrier_name", sa.String(length=120), nullable=True),
        sa.Column("shipping_reference", sa.String(length=120), nullable=True),
        sa.Column("expected_delivery_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="DRAFT"),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfqs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["quotation_id"], ["quotations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="SET NULL"),
        sa.CheckConstraint("quantity > 0", name="ck_po_qty_positive"),
        sa.CheckConstraint("unit_price > 0", name="ck_po_unit_price_positive"),
        sa.CheckConstraint("total_amount > 0", name="ck_po_total_amount_positive"),
        sa.UniqueConstraint("order_number", name="uq_po_order_number"),
        sa.UniqueConstraint("buyer_organization_id", "idempotency_key", name="uq_po_buyer_idempotency"),
    )
    op.create_index("idx_po_order_number", "purchase_orders", ["order_number"], unique=True)
    op.create_index("idx_po_buyer_status", "purchase_orders", ["buyer_organization_id", "status"], unique=False)
    op.create_index("idx_po_supplier_status", "purchase_orders", ["supplier_organization_id", "status"], unique=False)
    op.create_index("idx_po_quotation_id", "purchase_orders", ["quotation_id"], unique=False)


def downgrade() -> None:
    """Drop purchase_orders table."""
    op.drop_index("idx_po_quotation_id", table_name="purchase_orders")
    op.drop_index("idx_po_supplier_status", table_name="purchase_orders")
    op.drop_index("idx_po_buyer_status", table_name="purchase_orders")
    op.drop_index("idx_po_order_number", table_name="purchase_orders")
    op.drop_table("purchase_orders")
