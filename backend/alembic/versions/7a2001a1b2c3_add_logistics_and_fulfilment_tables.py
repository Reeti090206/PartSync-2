"""add_logistics_and_fulfilment_tables

Revision ID: 7a2001a1b2c3
Revises: 6e9004a1b2c3
Create Date: 2026-12-18 08:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "7a2001a1b2c3"
down_revision: Union[str, Sequence[str], None] = "6e9004a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Extend purchase_orders with fulfilment_status and create Phase 7 logistics tables."""
    op.add_column(
        "purchase_orders",
        sa.Column(
            "fulfilment_status",
            sa.String(length=30),
            nullable=False,
            server_default="UNFULFILLED",
        ),
    )

    op.create_table(
        "purchase_order_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("purchase_order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("line_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_inventory_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("part_number_snapshot", sa.String(length=120), nullable=True),
        sa.Column("part_name_snapshot", sa.String(length=255), nullable=False),
        sa.Column("ordered_quantity", sa.Integer(), nullable=False),
        sa.Column("allocated_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("shipped_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("delivered_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cancelled_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("returned_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unit", sa.String(length=30), nullable=False, server_default="units"),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("condition", sa.String(length=30), nullable=False, server_default="NEW"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["purchase_order_id"], ["purchase_orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_inventory_id"], ["inventory.id"], ondelete="SET NULL"),
        sa.CheckConstraint("ordered_quantity > 0", name="ck_po_items_ordered_positive"),
        sa.CheckConstraint("allocated_quantity >= 0", name="ck_po_items_allocated_non_neg"),
        sa.CheckConstraint("shipped_quantity >= 0", name="ck_po_items_shipped_non_neg"),
        sa.CheckConstraint("delivered_quantity >= 0", name="ck_po_items_delivered_non_neg"),
        sa.CheckConstraint("cancelled_quantity >= 0", name="ck_po_items_cancelled_non_neg"),
        sa.CheckConstraint("returned_quantity >= 0", name="ck_po_items_returned_non_neg"),
        sa.UniqueConstraint("purchase_order_id", "line_number", name="uq_po_items_line"),
    )
    op.create_index("idx_po_items_po", "purchase_order_items", ["purchase_order_id"], unique=False)
    op.create_index("idx_po_items_inventory", "purchase_order_items", ["source_inventory_id"], unique=False)

    op.create_table(
        "shipments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shipment_number", sa.String(length=40), nullable=False),
        sa.Column("purchase_order_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supplier_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("buyer_organization_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="CREATED"),
        sa.Column("carrier_code", sa.String(length=40), nullable=False, server_default="INTERNAL"),
        sa.Column("carrier_name", sa.String(length=120), nullable=True),
        sa.Column("tracking_number", sa.String(length=80), nullable=False),
        sa.Column("carrier_tracking_number", sa.String(length=120), nullable=True),
        sa.Column(
            "carrier_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("origin_city", sa.String(length=100), nullable=True),
        sa.Column("origin_state", sa.String(length=100), nullable=True),
        sa.Column("origin_country", sa.String(length=100), nullable=True),
        sa.Column("destination_city", sa.String(length=100), nullable=True),
        sa.Column("destination_state", sa.String(length=100), nullable=True),
        sa.Column("destination_country", sa.String(length=100), nullable=True),
        sa.Column("destination_address", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estimated_delivery_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_delivery_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["purchase_order_id"], ["purchase_orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["supplier_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["buyer_organization_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("shipment_number", name="uq_shipments_number"),
        sa.UniqueConstraint("tracking_number", name="uq_shipments_tracking_number"),
        sa.UniqueConstraint("supplier_organization_id", "idempotency_key", name="uq_shipments_supplier_idem"),
    )
    op.create_index("idx_shipments_number", "shipments", ["shipment_number"], unique=True)
    op.create_index("idx_shipments_po_status", "shipments", ["purchase_order_id", "status"], unique=False)
    op.create_index("idx_shipments_supplier_status", "shipments", ["supplier_organization_id", "status"], unique=False)
    op.create_index("idx_shipments_buyer_status", "shipments", ["buyer_organization_id", "status"], unique=False)
    op.create_index("idx_shipments_tracking_number", "shipments", ["tracking_number"], unique=False)

    op.create_table(
        "shipment_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("purchase_order_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("part_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_inventory_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("shipped_quantity", sa.Integer(), nullable=False),
        sa.Column("delivered_quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unit", sa.String(length=30), nullable=False, server_default="units"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["purchase_order_item_id"], ["purchase_order_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["part_id"], ["parts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_inventory_id"], ["inventory.id"], ondelete="SET NULL"),
        sa.CheckConstraint("shipped_quantity > 0", name="ck_shipment_items_qty_positive"),
        sa.CheckConstraint("delivered_quantity >= 0", name="ck_shipment_items_deliv_non_neg"),
        sa.CheckConstraint("delivered_quantity <= shipped_quantity", name="ck_shipment_items_deliv_lte_shipped"),
        sa.UniqueConstraint("shipment_id", "purchase_order_item_id", name="uq_shipment_items_po_item"),
    )
    op.create_index("idx_shipment_items_shipment", "shipment_items", ["shipment_id"], unique=False)
    op.create_index("idx_shipment_items_po_item", "shipment_items", ["purchase_order_item_id"], unique=False)

    op.create_table(
        "shipment_tracking_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("milestone_code", sa.String(length=30), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("location_text", sa.String(length=200), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=False, server_default="SUPPLIER_MANUAL"),
        sa.Column("event_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "raw_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("shipment_id", "idempotency_key", name="uq_tracking_events_ship_idem"),
    )
    op.create_index(
        "idx_tracking_events_shipment_ts",
        "shipment_tracking_events",
        ["shipment_id", "event_timestamp"],
        unique=False,
    )

    op.create_table(
        "shipment_milestones",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("milestone_code", sa.String(length=30), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("location_text", sa.String(length=200), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("idx_shipment_milestones_ship_ts", "shipment_milestones", ["shipment_id", "occurred_at"], unique=False)

    op.create_table(
        "delivery_confirmations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("confirmed_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("confirmed_by_org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_name", sa.String(length=160), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivery_notes", sa.Text(), nullable=True),
        sa.Column("proof_reference", sa.String(length=255), nullable=True),
        sa.Column("proof_storage_key", sa.String(length=500), nullable=True),
        sa.Column("confirmation_source", sa.String(length=40), nullable=False, server_default="BUYER_RECEIPT"),
        sa.Column("verified_condition", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column(
            "audit_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["confirmed_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["confirmed_by_org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("shipment_id", name="uq_delivery_confirmations_shipment"),
    )

    op.create_table(
        "delivery_exceptions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("shipment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("exception_type", sa.String(length=30), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False, server_default="MEDIUM"),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("reported_by_org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reported_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="OPEN"),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("resolved_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reported_by_org_id"], ["organizations.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reported_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["resolved_by_user_id"], ["users.id"], ondelete="SET NULL"),
    )
    op.create_index("idx_delivery_exceptions_ship_status", "delivery_exceptions", ["shipment_id", "status"], unique=False)

    op.create_table(
        "inventory_fulfilment_movements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("inventory_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("purchase_order_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("shipment_item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("movement_type", sa.String(length=40), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("before_available", sa.Integer(), nullable=False),
        sa.Column("after_available", sa.Integer(), nullable=False),
        sa.Column("before_reserved", sa.Integer(), nullable=False),
        sa.Column("after_reserved", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["inventory_id"], ["inventory.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["purchase_order_item_id"], ["purchase_order_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["shipment_item_id"], ["shipment_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("shipment_item_id", "movement_type", name="uq_inv_movement_item_type"),
    )
    op.create_index(
        "idx_inv_movements_inventory",
        "inventory_fulfilment_movements",
        ["inventory_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "idx_inv_movements_po_item",
        "inventory_fulfilment_movements",
        ["purchase_order_item_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop Phase 7 logistics tables and remove fulfilment_status from purchase_orders."""
    op.drop_index("idx_inv_movements_po_item", table_name="inventory_fulfilment_movements")
    op.drop_index("idx_inv_movements_inventory", table_name="inventory_fulfilment_movements")
    op.drop_table("inventory_fulfilment_movements")

    op.drop_index("idx_delivery_exceptions_ship_status", table_name="delivery_exceptions")
    op.drop_table("delivery_exceptions")

    op.drop_table("delivery_confirmations")

    op.drop_index("idx_shipment_milestones_ship_ts", table_name="shipment_milestones")
    op.drop_table("shipment_milestones")

    op.drop_index("idx_tracking_events_shipment_ts", table_name="shipment_tracking_events")
    op.drop_table("shipment_tracking_events")

    op.drop_index("idx_shipment_items_po_item", table_name="shipment_items")
    op.drop_index("idx_shipment_items_shipment", table_name="shipment_items")
    op.drop_table("shipment_items")

    op.drop_index("idx_shipments_tracking_number", table_name="shipments")
    op.drop_index("idx_shipments_buyer_status", table_name="shipments")
    op.drop_index("idx_shipments_supplier_status", table_name="shipments")
    op.drop_index("idx_shipments_po_status", table_name="shipments")
    op.drop_index("idx_shipments_number", table_name="shipments")
    op.drop_table("shipments")

    op.drop_index("idx_po_items_inventory", table_name="purchase_order_items")
    op.drop_index("idx_po_items_po", table_name="purchase_order_items")
    op.drop_table("purchase_order_items")

    op.drop_column("purchase_orders", "fulfilment_status")
