from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import configure_mappers

from app.db.enums import (
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    RequestStatus,
    ReservationStatus,
    UserRole,
)
from app.db.models import (
    Base,
    Inventory,
    InventoryImport,
    InventoryImportRow,
    Organization,
    Part,
    PartAlias,
    PartRequest,
    Reservation,
    SupplierOffer,
    User,
)

EXPECTED_TABLES = {
    "organizations",
    "users",
    "parts",
    "part_aliases",
    "inventory",
    "inventory_imports",
    "inventory_import_rows",
    "part_requests",
    "supplier_offers",
    "reservations",
    "transactions",
    "verification_logs",
    "notifications",
    "rfqs",
    "rfq_targets",
    "procurement_events",
    "quotations",
    "quotation_versions",
    "purchase_orders",
    "purchase_order_items",
    "shipments",
    "shipment_items",
    "shipment_tracking_events",
    "shipment_milestones",
    "delivery_confirmations",
    "delivery_exceptions",
    "inventory_fulfilment_movements",
    "blind_discovery_matches",
    "blind_requests",
    "blind_offers",
}


def test_all_12_tables_registered() -> None:
    configure_mappers()
    assert set(Base.metadata.tables.keys()) == EXPECTED_TABLES


def test_all_tables_use_uuid_primary_keys() -> None:
    for table_name, table in Base.metadata.tables.items():
        pk_cols = list(table.primary_key.columns)
        assert len(pk_cols) == 1, f"{table_name} must have a single PK"
        assert pk_cols[0].name == "id"
        assert isinstance(pk_cols[0].type, PG_UUID), f"{table_name}.id must be UUID"


def test_inventory_required_columns_and_constraints() -> None:
    inv_table = Base.metadata.tables["inventory"]
    required_cols = {
        "organization_id",
        "part_id",
        "original_name",
        "available_quantity",
        "reserved_quantity",
        "unit_price",
        "currency",
        "condition",
        "verification_status",
        "last_verified_at",
    }
    assert required_cols.issubset(set(inv_table.columns.keys()))

    unique_names = {
        c.name for c in inv_table.constraints if isinstance(c, UniqueConstraint)
    }
    assert "uq_inventory_org_part_cond" in unique_names

    check_names = {
        c.name for c in inv_table.constraints if isinstance(c, CheckConstraint)
    }
    assert {
        "ck_inventory_available_non_negative",
        "ck_inventory_reserved_non_negative",
        "ck_inventory_reserved_lte_available",
        "ck_inventory_price_non_negative",
    }.issubset(check_names)


def test_canonical_part_has_jsonb_specs_and_separate_from_inventory() -> None:
    parts_table = Base.metadata.tables["parts"]
    assert isinstance(parts_table.columns["specs"].type, JSONB)
    assert "organization_id" not in parts_table.columns


def test_model_instantiation_and_relationships() -> None:
    org = Organization(
        id=uuid4(),
        name="Factory Alpha",
        org_type=OrgType.FACTORY,
        address="Sector 4, MIHAN SEZ",
        city="Nagpur",
        state="Maharashtra",
        latitude=21.0583,
        longitude=79.0485,
        location="POINT(79.0485 21.0583)",
        contact_email="ops@factoryalpha.example",
        is_synthetic=True,
    )
    user = User(
        id=uuid4(),
        organization=org,
        email="aarav@factoryalpha.example",
        password_hash="hashed",
        full_name="Aarav Deshmukh",
        role=UserRole.ORG_ADMIN,
    )
    part = Part(
        id=uuid4(),
        canonical_part_number="6205-2RS",
        name="Deep Groove Ball Bearing 6205-2RS",
        category="Bearings",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
        is_synthetic=True,
    )
    alias = PartAlias(part=part, alias_part_number="6205 2RS1")
    inv = Inventory(
        organization=org,
        part=part,
        original_name="Ball Bearing 25x52x15 Rubber Seal",
        available_quantity=8,
        reserved_quantity=3,
        unit_price=Decimal("395.00"),
        currency="INR",
        condition=PartCondition.NEW,
        verification_status=InventoryVerificationStatus.VERIFIED,
        last_verified_at=datetime.now(timezone.utc),
        is_synthetic=True,
    )
    req = PartRequest(
        requester_org=org,
        creator=user,
        part=part,
        requested_part_number="6205-2RS",
        quantity_needed=4,
        status=RequestStatus.OPEN,
    )
    offer = SupplierOffer(
        request=req,
        supplier_org=org,
        inventory=inv,
        submitter=user,
        offered_quantity=3,
        unit_price=Decimal("395.00"),
    )
    reservation = Reservation(
        offer=offer,
        request=req,
        inventory=inv,
        buyer_org=org,
        supplier_org=org,
        quantity_reserved=3,
        total_price=Decimal("1185.00"),
        status=ReservationStatus.ACTIVE,
    )

    assert inv.free_quantity == 5
    assert alias.part.canonical_part_number == "6205-2RS"
    assert reservation.offer is offer
    assert user.organization is org

    imp = InventoryImport(
        id=uuid4(),
        organization=org,
        uploader=user,
        file_name="supplier_stock.csv",
        file_type="CSV",
        file_size_bytes=128,
        total_rows=1,
    )
    row = InventoryImportRow(
        import_job=imp,
        organization_id=org.id,
        row_number=1,
        raw_data={"Part Number": "6205-2RS", "Qty": "5"},
    )
    assert row.import_job is imp
    assert row.organization_id == org.id
