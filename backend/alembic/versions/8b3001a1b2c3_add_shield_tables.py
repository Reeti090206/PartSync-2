"""Add PartSync Shield tables (shield_requests, shield_matches).

Revision ID: 8b3001a1b2c3
Revises: 7a2001a1b2c3
Create Date: 2026-12-25 13:50:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8b3001a1b2c3"
down_revision: Union[str, None] = "7a2001a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shield_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("buyer_org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("requested_part_number", sa.String(length=120), nullable=True),
        sa.Column("normalized_part_number", sa.String(length=120), nullable=True),
        sa.Column("part_name", sa.String(length=255), nullable=False),
        sa.Column("requested_quantity", sa.Integer(), nullable=False),
        sa.Column("urgency", sa.String(length=20), nullable=False, server_default="MEDIUM"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="OPEN"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("requested_quantity > 0", name="ck_shield_requests_qty_positive"),
    )
    op.create_index("idx_shield_requests_buyer_org", "shield_requests", ["buyer_org_id", "created_at"])
    op.create_index("idx_shield_requests_status", "shield_requests", ["status"])

    op.create_table(
        "shield_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shield_request_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("shield_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("supplier_org_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("inventory_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("inventory.id", ondelete="CASCADE"), nullable=False),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("parts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("match_type", sa.String(length=30), nullable=False),
        sa.Column("availability_band", sa.String(length=20), nullable=False),
        sa.Column("condition", sa.String(length=30), nullable=False, server_default="NEW"),
        sa.Column("region_label", sa.String(length=120), nullable=False),
        sa.Column("anonymous_label", sa.String(length=60), nullable=False),
        sa.Column("introduction_status", sa.String(length=30), nullable=False, server_default="DISCOVERED"),
        sa.Column("buyer_consent", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("supplier_consent", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("buyer_note", sa.Text(), nullable=True),
        sa.Column("supplier_note", sa.Text(), nullable=True),
        sa.Column("revealed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_shield_matches_request", "shield_matches", ["shield_request_id"])
    op.create_index("idx_shield_matches_supplier_org", "shield_matches", ["supplier_org_id", "introduction_status"])


def downgrade() -> None:
    op.drop_index("idx_shield_matches_supplier_org", table_name="shield_matches")
    op.drop_index("idx_shield_matches_request", table_name="shield_matches")
    op.drop_table("shield_matches")
    op.drop_index("idx_shield_requests_status", table_name="shield_requests")
    op.drop_index("idx_shield_requests_buyer_org", table_name="shield_requests")
    op.drop_table("shield_requests")
