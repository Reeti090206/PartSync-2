"""add_blind_discovery_org_preferences

Revision ID: 8b1001a1b2c3
Revises: 7a2001a1b2c3
Create Date: 2026-12-25 13:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "8b1001a1b2c3"
down_revision: Union[str, Sequence[str], None] = "7a2001a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add organization-level Blind Inventory Discovery privacy preferences."""
    op.add_column(
        "organizations",
        sa.Column(
            "blind_discovery_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "blind_allow_exact_match",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "blind_allow_potential_match",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "blind_min_order_quantity",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.add_column(
        "organizations",
        sa.Column(
            "blind_permitted_categories",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    op.create_check_constraint(
        "ck_orgs_blind_min_qty_positive",
        "organizations",
        "blind_min_order_quantity >= 1",
    )


def downgrade() -> None:
    """Remove organization-level Blind Inventory Discovery privacy preferences."""
    op.drop_constraint("ck_orgs_blind_min_qty_positive", "organizations", type_="check")
    op.drop_column("organizations", "blind_permitted_categories")
    op.drop_column("organizations", "blind_min_order_quantity")
    op.drop_column("organizations", "blind_allow_potential_match")
    op.drop_column("organizations", "blind_allow_exact_match")
    op.drop_column("organizations", "blind_discovery_enabled")
