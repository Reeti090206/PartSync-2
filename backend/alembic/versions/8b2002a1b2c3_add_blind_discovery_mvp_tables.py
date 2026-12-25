"""add_blind_discovery_mvp_tables

Revision ID: 8b2002a1b2c3
Revises: 8b1001a1b2c3
Create Date: 2026-12-25 13:55:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "8b2002a1b2c3"
down_revision: Union[str, Sequence[str], None] = "8b1001a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "blind_discovery_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("anon_supplier_ref", sa.String(length=24), nullable=False),
        sa.Column("buyer_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("inventory_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("match_type", sa.String(length=30), nullable=False, server_default="EXACT"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["inventory_id"], ["inventory.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("anon_supplier_ref"),
    )
    op.create_index("idx_blind_matches_buyer", "blind_discovery_matches", ["buyer_organization_id"])
    op.create_index("idx_blind_matches_ref", "blind_discovery_matches", ["anon_supplier_ref"], unique=True)

    op.create_table(
        "blind_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("request_number", sa.String(length=32), nullable=False),
        sa.Column("match_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("anon_buyer_ref", sa.String(length=24), nullable=False),
        sa.Column("anon_supplier_ref", sa.String(length=24), nullable=False),
        sa.Column("buyer_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("inventory_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("requested_part_number", sa.String(length=120), nullable=False),
        sa.Column("requested_part_name", sa.String(length=255), nullable=False),
        sa.Column("required_quantity", sa.Integer(), nullable=False),
        sa.Column(
            "specifications",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("delivery_requirements", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="PENDING"),
        sa.Column("disclosure_status", sa.String(length=30), nullable=False, server_default="HIDDEN"),
        sa.Column("disclosure_requested_by", sa.String(length=20), nullable=True),
        sa.Column("buyer_disclosure_approved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("supplier_disclosure_approved", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("disclosed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_offer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("purchase_order_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("required_quantity > 0", name="ck_blind_requests_qty_positive"),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["inventory_id"], ["inventory.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["match_id"], ["blind_discovery_matches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["purchase_order_id"], ["purchase_orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_number"),
    )
    op.create_index("idx_blind_requests_buyer", "blind_requests", ["buyer_organization_id", "status"])
    op.create_index("idx_blind_requests_supplier", "blind_requests", ["supplier_organization_id", "status"])

    op.create_table(
        "blind_offers",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("blind_request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("offered_quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column(
            "condition",
            sa.Enum("NEW", "REFURBISHED", "SURPLUS_UNUSED", "USED_TESTED", name="part_condition_enum", native_enum=False, length=30),
            nullable=False,
            server_default="NEW",
        ),
        sa.Column("delivery_estimate", sa.String(length=120), nullable=False, server_default="2-3 business days"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="SUBMITTED"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("offered_quantity > 0", name="ck_blind_offers_qty_positive"),
        sa.CheckConstraint("unit_price >= 0", name="ck_blind_offers_price_non_negative"),
        sa.ForeignKeyConstraint(["blind_request_id"], ["blind_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("idx_blind_offers_request", "blind_offers", ["blind_request_id"])


def downgrade() -> None:
    op.drop_index("idx_blind_offers_request", table_name="blind_offers")
    op.drop_table("blind_offers")
    op.drop_index("idx_blind_requests_supplier", table_name="blind_requests")
    op.drop_index("idx_blind_requests_buyer", table_name="blind_requests")
    op.drop_table("blind_requests")
    op.drop_index("idx_blind_matches_ref", table_name="blind_discovery_matches")
    op.drop_index("idx_blind_matches_buyer", table_name="blind_discovery_matches")
    op.drop_table("blind_discovery_matches")
