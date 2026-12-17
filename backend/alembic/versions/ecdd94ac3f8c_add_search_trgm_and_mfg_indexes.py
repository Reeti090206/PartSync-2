"""add_search_trgm_and_mfg_indexes

Revision ID: ecdd94ac3f8c
Revises: cb8dd98a6e3e
Create Date: 2026-12-17 23:45:19.777559

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'ecdd94ac3f8c'
down_revision: Union[str, Sequence[str], None] = 'cb8dd98a6e3e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add PostgreSQL trigram and manufacturer FTS indexes on parts."""
    op.create_index(
        'idx_parts_manufacturer_trgm',
        'parts',
        ['manufacturer'],
        unique=False,
        postgresql_using='gin',
        postgresql_ops={'manufacturer': 'gin_trgm_ops'},
    )
    op.create_index(
        'idx_parts_description_trgm',
        'parts',
        ['description'],
        unique=False,
        postgresql_using='gin',
        postgresql_ops={'description': 'gin_trgm_ops'},
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_parts_manufacturer_fts "
        "ON parts USING gin (to_tsvector('english', coalesce(manufacturer, '')));"
    )


def downgrade() -> None:
    """Drop PostgreSQL trigram and manufacturer FTS indexes on parts."""
    op.execute("DROP INDEX IF EXISTS idx_parts_manufacturer_fts;")
    op.drop_index(
        'idx_parts_description_trgm',
        table_name='parts',
        postgresql_using='gin',
    )
    op.drop_index(
        'idx_parts_manufacturer_trgm',
        table_name='parts',
        postgresql_using='gin',
    )
