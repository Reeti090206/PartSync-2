"""add_import_staging_tables

Revision ID: 404046e16057
Revises: ecdd94ac3f8c
Create Date: 2026-12-18 00:30:54.394551

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '404046e16057'
down_revision: Union[str, Sequence[str], None] = 'ecdd94ac3f8c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Extend inventory_imports with workflow/provenance fields and add inventory_import_rows."""
    op.add_column(
        'inventory_imports',
        sa.Column('file_size_bytes', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('file_sha256', sa.String(length=64), nullable=True),
    )
    op.add_column(
        'inventory_imports',
        sa.Column(
            'workflow_status',
            sa.Enum(
                'UPLOADED',
                'MAPPED',
                'VALIDATED',
                'PREVIEW_READY',
                'APPROVED',
                'EXECUTING',
                'COMPLETED',
                'COMPLETED_WITH_ERRORS',
                'FAILED',
                'CANCELLED',
                name='import_workflow_status_enum',
                native_enum=False,
                length=30,
            ),
            server_default='UPLOADED',
            nullable=False,
        ),
    )
    op.add_column(
        'inventory_imports',
        sa.Column(
            'quantity_mode',
            sa.Enum(
                'REPLACE',
                'INCREMENT',
                name='import_quantity_mode_enum',
                native_enum=False,
                length=20,
            ),
            server_default='REPLACE',
            nullable=False,
        ),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('detected_headers', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('column_mapping', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('mapping_confidence', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('valid_rows', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('warning_rows', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('duplicate_rows', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('manual_review_rows', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('skipped_rows', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('approved_by', sa.UUID(), nullable=True),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('executed_by', sa.UUID(), nullable=True),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('execution_idempotency_key', sa.String(length=120), nullable=True),
    )
    op.add_column(
        'inventory_imports',
        sa.Column('is_synthetic', sa.Boolean(), server_default='false', nullable=False),
    )

    op.create_foreign_key(
        'fk_inventory_imports_approved_by_users',
        'inventory_imports',
        'users',
        ['approved_by'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_foreign_key(
        'fk_inventory_imports_executed_by_users',
        'inventory_imports',
        'users',
        ['executed_by'],
        ['id'],
        ondelete='SET NULL',
    )
    op.create_check_constraint('ck_imports_file_size_non_negative', 'inventory_imports', 'file_size_bytes >= 0')
    op.create_check_constraint('ck_imports_valid_non_negative', 'inventory_imports', 'valid_rows >= 0')
    op.create_check_constraint('ck_imports_warning_non_negative', 'inventory_imports', 'warning_rows >= 0')
    op.create_check_constraint('ck_imports_duplicate_non_negative', 'inventory_imports', 'duplicate_rows >= 0')
    op.create_check_constraint('ck_imports_manual_review_non_negative', 'inventory_imports', 'manual_review_rows >= 0')
    op.create_check_constraint('ck_imports_skipped_non_negative', 'inventory_imports', 'skipped_rows >= 0')
    op.create_index(
        'idx_imports_org_workflow',
        'inventory_imports',
        ['organization_id', 'workflow_status', 'created_at'],
        unique=False,
    )

    op.create_table(
        'inventory_import_rows',
        sa.Column('import_id', sa.UUID(), nullable=False),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('row_number', sa.Integer(), nullable=False),
        sa.Column('raw_data', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('raw_part_number', sa.String(length=120), nullable=True),
        sa.Column('normalized_part_number', sa.String(length=120), nullable=True),
        sa.Column('raw_name', sa.Text(), nullable=True),
        sa.Column('normalized_name', sa.Text(), nullable=True),
        sa.Column('raw_manufacturer', sa.String(length=120), nullable=True),
        sa.Column('normalized_manufacturer', sa.String(length=120), nullable=True),
        sa.Column('category', sa.String(length=100), nullable=True),
        sa.Column('raw_quantity', sa.String(length=64), nullable=True),
        sa.Column('normalized_quantity', sa.Integer(), nullable=True),
        sa.Column('raw_unit', sa.String(length=32), nullable=True),
        sa.Column('normalized_unit', sa.String(length=32), nullable=True),
        sa.Column('unit_price', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('currency', sa.String(length=3), server_default='INR', nullable=False),
        sa.Column(
            'condition',
            sa.Enum(
                'NEW',
                'REFURBISHED',
                'SURPLUS_UNUSED',
                'USED_TESTED',
                name='part_condition_enum',
                native_enum=False,
                length=30,
            ),
            nullable=True,
        ),
        sa.Column('warehouse_location', sa.String(length=120), nullable=True),
        sa.Column('extracted_specs', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column('normalization_provenance', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
        sa.Column(
            'validation_status',
            sa.Enum(
                'PENDING',
                'VALID',
                'WARNING',
                'INVALID',
                'DUPLICATE',
                'MANUAL_REVIEW',
                name='import_row_validation_status_enum',
                native_enum=False,
                length=30,
            ),
            server_default='PENDING',
            nullable=False,
        ),
        sa.Column('errors', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('warnings', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column(
            'match_status',
            sa.Enum(
                'UNPROCESSED',
                'EXACT_CANONICAL',
                'EXACT_ALIAS',
                'EXACT_MANUFACTURER',
                'FUZZY_CANDIDATES',
                'AMBIGUOUS',
                'UNMATCHED',
                'MANUAL_SELECTED',
                'CREATE_NEW_PART',
                name='import_match_status_enum',
                native_enum=False,
                length=30,
            ),
            server_default='UNPROCESSED',
            nullable=False,
        ),
        sa.Column('matched_part_id', sa.UUID(), nullable=True),
        sa.Column('match_candidates', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
        sa.Column('match_explanation', sa.Text(), nullable=True),
        sa.Column('create_new_part_approved', sa.Boolean(), server_default='false', nullable=False),
        sa.Column('proposed_part_category', sa.String(length=100), nullable=True),
        sa.Column(
            'action',
            sa.Enum(
                'PENDING',
                'INSERT',
                'UPDATE',
                'SKIP',
                'ERROR',
                name='import_row_action_enum',
                native_enum=False,
                length=20,
            ),
            server_default='PENDING',
            nullable=False,
        ),
        sa.Column(
            'execution_status',
            sa.Enum(
                'PENDING',
                'APPLIED',
                'SKIPPED',
                'FAILED',
                name='import_row_execution_status_enum',
                native_enum=False,
                length=20,
            ),
            server_default='PENDING',
            nullable=False,
        ),
        sa.Column('target_inventory_id', sa.UUID(), nullable=True),
        sa.Column('resulting_inventory_id', sa.UUID(), nullable=True),
        sa.Column('execution_error', sa.Text(), nullable=True),
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('normalized_quantity IS NULL OR normalized_quantity >= 0', name='ck_import_rows_qty_non_negative'),
        sa.CheckConstraint('row_number >= 1', name='ck_import_rows_row_num_positive'),
        sa.CheckConstraint('unit_price IS NULL OR unit_price >= 0', name='ck_import_rows_price_non_negative'),
        sa.ForeignKeyConstraint(['import_id'], ['inventory_imports.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['matched_part_id'], ['parts.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['resulting_inventory_id'], ['inventory.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['target_inventory_id'], ['inventory.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('import_id', 'row_number', name='uq_import_rows_import_row_num'),
    )
    op.create_index('idx_import_rows_import_status', 'inventory_import_rows', ['import_id', 'validation_status'], unique=False)
    op.create_index('idx_import_rows_matched_part', 'inventory_import_rows', ['matched_part_id'], unique=False)
    op.create_index('idx_import_rows_norm_pn', 'inventory_import_rows', ['import_id', 'normalized_part_number'], unique=False)
    op.create_index('idx_import_rows_org_import', 'inventory_import_rows', ['organization_id', 'import_id'], unique=False)


def downgrade() -> None:
    """Safely remove import staging table and Phase 5 extensions on inventory_imports."""
    op.drop_index('idx_import_rows_org_import', table_name='inventory_import_rows')
    op.drop_index('idx_import_rows_norm_pn', table_name='inventory_import_rows')
    op.drop_index('idx_import_rows_matched_part', table_name='inventory_import_rows')
    op.drop_index('idx_import_rows_import_status', table_name='inventory_import_rows')
    op.drop_table('inventory_import_rows')

    op.drop_index('idx_imports_org_workflow', table_name='inventory_imports')
    op.drop_constraint('ck_imports_skipped_non_negative', 'inventory_imports', type_='check')
    op.drop_constraint('ck_imports_manual_review_non_negative', 'inventory_imports', type_='check')
    op.drop_constraint('ck_imports_duplicate_non_negative', 'inventory_imports', type_='check')
    op.drop_constraint('ck_imports_warning_non_negative', 'inventory_imports', type_='check')
    op.drop_constraint('ck_imports_valid_non_negative', 'inventory_imports', type_='check')
    op.drop_constraint('ck_imports_file_size_non_negative', 'inventory_imports', type_='check')
    op.drop_constraint('fk_inventory_imports_executed_by_users', 'inventory_imports', type_='foreignkey')
    op.drop_constraint('fk_inventory_imports_approved_by_users', 'inventory_imports', type_='foreignkey')

    for col_name in (
        'is_synthetic',
        'execution_idempotency_key',
        'executed_by',
        'approved_at',
        'approved_by',
        'skipped_rows',
        'manual_review_rows',
        'duplicate_rows',
        'warning_rows',
        'valid_rows',
        'mapping_confidence',
        'column_mapping',
        'detected_headers',
        'quantity_mode',
        'workflow_status',
        'file_sha256',
        'file_size_bytes',
    ):
        op.drop_column('inventory_imports', col_name)
