"""add_supplier_profile_columns

Revision ID: 6b2001a1b2c3
Revises: 404046e16057
Create Date: 2026-12-18 07:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "6b2001a1b2c3"
down_revision: Union[str, Sequence[str], None] = "404046e16057"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add public supplier discovery, category, and coordinate-privacy columns to organizations."""
    op.add_column(
        "organizations",
        sa.Column("is_discoverable", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.add_column(
        "organizations",
        sa.Column("public_description", sa.Text(), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "supplier_categories",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "supported_manufacturers",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column("hide_exact_coordinates", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "organizations",
        sa.Column("show_public_contact", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column(
        "organizations",
        sa.Column("public_contact_email", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "organizations",
        sa.Column("public_contact_phone", sa.String(length=50), nullable=True),
    )
    op.create_index(
        "idx_orgs_discoverable_status",
        "organizations",
        ["is_discoverable", "verification_status", "org_type"],
        unique=False,
    )


def downgrade() -> None:
    """Remove Phase 6 supplier discovery columns from organizations."""
    op.drop_index("idx_orgs_discoverable_status", table_name="organizations")
    op.drop_column("organizations", "public_contact_phone")
    op.drop_column("organizations", "public_contact_email")
    op.drop_column("organizations", "show_public_contact")
    op.drop_column("organizations", "hide_exact_coordinates")
    op.drop_column("organizations", "supported_manufacturers")
    op.drop_column("organizations", "supplier_categories")
    op.drop_column("organizations", "public_description")
    op.drop_column("organizations", "is_discoverable")
