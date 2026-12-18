"""add_quotation_tables

Revision ID: 6d7003a1b2c3
Revises: 6c6002a1b2c3
Create Date: 2026-12-18 07:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "6d7003a1b2c3"
down_revision: Union[str, Sequence[str], None] = "6c6002a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create quotations and quotation_versions tables."""
    op.create_table(
        "quotations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("quotation_number", sa.String(length=40), nullable=False),
        sa.Column("rfq_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rfq_target_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_inventory_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("compatibility_classification", sa.String(length=40), nullable=False, server_default="EXACT"),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("offered_quantity", sa.Integer(), nullable=False),
        sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("condition", sa.String(length=30), nullable=False, server_default="NEW"),
        sa.Column("warranty_terms", sa.String(length=500), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfqs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["rfq_target_id"], ["rfq_targets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_inventory_id"], ["inventory.id"], ondelete="SET NULL"),
        sa.CheckConstraint("unit_price > 0", name="ck_quotations_unit_price_positive"),
        sa.CheckConstraint("offered_quantity > 0", name="ck_quotations_qty_positive"),
        sa.CheckConstraint("lead_time_days >= 0", name="ck_quotations_lead_time_non_negative"),
        sa.UniqueConstraint("quotation_number", name="uq_quotations_number"),
        sa.UniqueConstraint("rfq_id", "supplier_organization_id", name="uq_quotations_rfq_supplier"),
    )
    op.create_index("idx_quotations_number", "quotations", ["quotation_number"], unique=True)
    op.create_index("idx_quotations_rfq_status", "quotations", ["rfq_id", "status"], unique=False)
    op.create_index("idx_quotations_supplier_status", "quotations", ["supplier_organization_id", "status"], unique=False)

    op.create_table(
        "quotation_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("quotation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("compatibility_classification", sa.String(length=40), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("offered_quantity", sa.Integer(), nullable=False),
        sa.Column("lead_time_days", sa.Integer(), nullable=False),
        sa.Column("condition", sa.String(length=30), nullable=False),
        sa.Column("warranty_terms", sa.String(length=500), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["quotation_id"], ["quotations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("quotation_id", "version_number", name="uq_quotation_versions_num"),
    )
    op.create_index("idx_quotation_versions_quote", "quotation_versions", ["quotation_id", "version_number"], unique=False)


def downgrade() -> None:
    """Drop quotation_versions and quotations tables."""
    op.drop_index("idx_quotation_versions_quote", table_name="quotation_versions")
    op.drop_table("quotation_versions")

    op.drop_index("idx_quotations_supplier_status", table_name="quotations")
    op.drop_index("idx_quotations_rfq_status", table_name="quotations")
    op.drop_index("idx_quotations_number", table_name="quotations")
    op.drop_table("quotations")
