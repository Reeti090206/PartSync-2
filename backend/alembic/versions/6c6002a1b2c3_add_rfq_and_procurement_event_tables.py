"""add_rfq_and_procurement_event_tables

Revision ID: 6c6002a1b2c3
Revises: 6b2001a1b2c3
Create Date: 2026-12-18 07:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "6c6002a1b2c3"
down_revision: Union[str, Sequence[str], None] = "6b2001a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create rfqs, rfq_targets, and procurement_events tables."""
    op.create_table(
        "rfqs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("rfq_number", sa.String(length=40), nullable=False),
        sa.Column("buyer_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("requested_part_number", sa.String(length=120), nullable=True),
        sa.Column("requested_part_name", sa.String(length=255), nullable=False),
        sa.Column("requested_manufacturer", sa.String(length=120), nullable=True),
        sa.Column("required_quantity", sa.Integer(), nullable=False),
        sa.Column("unit", sa.String(length=30), nullable=False, server_default="units"),
        sa.Column("required_delivery_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_city", sa.String(length=100), nullable=True),
        sa.Column("delivery_state", sa.String(length=100), nullable=True),
        sa.Column("delivery_country", sa.String(length=100), nullable=True),
        sa.Column("technical_notes", sa.Text(), nullable=True),
        sa.Column("urgency", sa.String(length=20), nullable=False, server_default="MEDIUM"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="DRAFT"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("selected_quotation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="SET NULL"),
        sa.CheckConstraint("required_quantity > 0", name="ck_rfqs_required_qty_positive"),
        sa.UniqueConstraint("rfq_number", name="uq_rfqs_rfq_number"),
        sa.UniqueConstraint("buyer_organization_id", "idempotency_key", name="uq_rfqs_buyer_idempotency"),
    )
    op.create_index("idx_rfqs_rfq_number", "rfqs", ["rfq_number"], unique=True)
    op.create_index("idx_rfqs_buyer_status", "rfqs", ["buyer_organization_id", "status"], unique=False)
    op.create_index("idx_rfqs_part_id", "rfqs", ["part_id"], unique=False)

    op.create_table(
        "rfq_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("rfq_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_inventory_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("invited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("supplier_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["rfq_id"], ["rfqs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["source_inventory_id"], ["inventory.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("rfq_id", "supplier_organization_id", name="uq_rfq_targets_rfq_supplier"),
    )
    op.create_index(
        "idx_rfq_targets_supplier_status",
        "rfq_targets",
        ["supplier_organization_id", "target_status"],
        unique=False,
    )

    op.create_table(
        "procurement_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("entity_type", sa.String(length=30), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("previous_status", sa.String(length=40), nullable=True),
        sa.Column("new_status", sa.String(length=40), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "idx_procurement_events_entity",
        "procurement_events",
        ["entity_type", "entity_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "idx_procurement_events_org",
        "procurement_events",
        ["organization_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Drop procurement_events, rfq_targets, and rfqs tables."""
    op.drop_index("idx_procurement_events_org", table_name="procurement_events")
    op.drop_index("idx_procurement_events_entity", table_name="procurement_events")
    op.drop_table("procurement_events")

    op.drop_index("idx_rfq_targets_supplier_status", table_name="rfq_targets")
    op.drop_table("rfq_targets")

    op.drop_index("idx_rfqs_part_id", table_name="rfqs")
    op.drop_index("idx_rfqs_buyer_status", table_name="rfqs")
    op.drop_index("idx_rfqs_rfq_number", table_name="rfqs")
    op.drop_table("rfqs")
