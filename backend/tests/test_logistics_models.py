from datetime import datetime, timezone
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.enums import (
    DeliveryExceptionType,
    InventoryMovementType,
    OrgType,
    PartCondition,
    PurchaseOrderStatus,
    ShipmentMilestoneCode,
    ShipmentStatus,
    UserRole,
    VerificationStatus,
)
from app.db.models import (
    Base,
    DeliveryConfirmation,
    DeliveryException,
    Inventory,
    InventoryFulfilmentMovement,
    Organization,
    Part,
    PurchaseOrder,
    PurchaseOrderItem,
    Shipment,
    ShipmentItem,
    ShipmentMilestone,
    ShipmentTrackingEvent,
    User,
)


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(_type: PG_UUID, _compiler: object, **_kw: object) -> str:
    return "CHAR(36)"


@compiles(Geography, "sqlite")
def _compile_geography_sqlite(_type: Geography, _compiler: object, **_kw: object) -> str:
    return "TEXT"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "TEXT"


@compiles(TSVECTOR, "sqlite")
def _compile_tsvector_sqlite(_type: TSVECTOR, _compiler: object, **_kw: object) -> str:
    return "TEXT"


def _prepare_sqlite_tables() -> None:
    for table in Base.metadata.tables.values():
        table = cast(Table, table)
        for col in table.columns:
            if col.server_default is not None:
                text_val = str(getattr(col.server_default, "arg", ""))
                if any(tok in text_val for tok in ("gen_random_uuid", "now()", "{}", "[]")):
                    col.server_default = None
            if col.computed is not None:
                col.computed = None
        for idx in list(table.indexes):
            if idx.name in {
                "idx_orgs_location",
                "idx_parts_search_vector",
                "idx_parts_name_trgm",
                "idx_parts_pn_trgm",
                "idx_parts_specs",
                "idx_part_aliases_pn_trgm",
                "idx_part_aliases_desc_trgm",
                "idx_inventory_available_stock",
            }:
                table.indexes.discard(idx)


def test_logistics_models_constraints_and_relationships() -> None:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys=ON")
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        buyer = Organization(
            id=uuid4(), name="Alpha", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="MIHAN", city="Nagpur", state="MH", country="India", latitude=21.05, longitude=79.04,
            location="POINT(79.04 21.05)", contact_email="a@example.com", created_at=now, updated_at=now,
        )
        sup = Organization(
            id=uuid4(), name="Butibori", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori", city="Nagpur", state="MH", country="India", latitude=20.92, longitude=79.00,
            location="POINT(79.00 20.92)", contact_email="s@example.com", created_at=now, updated_at=now,
        )
        user = User(
            id=uuid4(), organization_id=sup.id, email="u@s.com", password_hash="x",
            full_name="Sup", role=UserRole.ORG_ADMIN, created_at=now, updated_at=now,
        )
        part = Part(
            id=uuid4(), canonical_part_number="6205-2RS", name="Bearing",
            category="Bearings", manufacturer="SKF", created_at=now, updated_at=now,
        )
        db.add_all([buyer, sup, user, part])
        db.flush()

        inv = Inventory(
            id=uuid4(), organization_id=sup.id, part_id=part.id,
            original_name="SKF 6205-2RS", available_quantity=20, reserved_quantity=0,
            condition=PartCondition.NEW, last_verified_at=now, created_at=now, updated_at=now,
        )
        po = PurchaseOrder(
            id=uuid4(), order_number="PO-20261218-0001", buyer_organization_id=buyer.id,
            supplier_organization_id=sup.id, created_by_user_id=user.id, part_id=part.id,
            part_name_snapshot="Bearing", quantity=10, unit="pcs",
            unit_price=Decimal("400.00"), total_amount=Decimal("4000.00"),
            status=PurchaseOrderStatus.ACKNOWLEDGED,
        )
        db.add_all([inv, po])
        db.flush()

        po_item = PurchaseOrderItem(
            id=uuid4(), purchase_order_id=po.id, line_number=1, part_id=part.id,
            source_inventory_id=inv.id, part_name_snapshot="Bearing", ordered_quantity=10,
            unit="pcs", unit_price=Decimal("400.00"),
        )
        shipment = Shipment(
            id=uuid4(), shipment_number="SHP-20261218-0001", purchase_order_id=po.id,
            supplier_organization_id=sup.id, buyer_organization_id=buyer.id,
            created_by_user_id=user.id, status=ShipmentStatus.CREATED,
            tracking_number="PS-TRK-0001",
        )
        db.add_all([po_item, shipment])
        db.flush()

        ship_item = ShipmentItem(
            id=uuid4(), shipment_id=shipment.id, purchase_order_item_id=po_item.id,
            part_id=part.id, source_inventory_id=inv.id, shipped_quantity=4, unit="pcs",
        )
        db.add(ship_item)
        db.flush()

        db.add_all(
            [
                ShipmentTrackingEvent(
                    id=uuid4(), shipment_id=shipment.id, actor_user_id=user.id,
                    event_type="SHIPMENT_CREATED", status=ShipmentStatus.CREATED,
                    milestone_code=ShipmentMilestoneCode.CREATED, description="Created",
                ),
                ShipmentMilestone(
                    id=uuid4(), shipment_id=shipment.id, milestone_code=ShipmentMilestoneCode.CREATED,
                    title="Shipment Created", recorded_by_user_id=user.id,
                ),
                DeliveryConfirmation(
                    id=uuid4(), shipment_id=shipment.id, confirmed_by_user_id=user.id,
                    confirmed_by_org_id=buyer.id, recipient_name="Warehouse Lead",
                    proof_storage_key="private/pod/doc-1.png",
                ),
                DeliveryException(
                    id=uuid4(), shipment_id=shipment.id, exception_type=DeliveryExceptionType.DELAYED,
                    description="Highway checkpoint delay", reported_by_org_id=sup.id,
                    reported_by_user_id=user.id,
                ),
                InventoryFulfilmentMovement(
                    id=uuid4(), inventory_id=inv.id, purchase_order_item_id=po_item.id,
                    shipment_item_id=ship_item.id, actor_user_id=user.id,
                    movement_type=InventoryMovementType.RESERVE_FOR_SHIPMENT,
                    quantity=4, before_available=20, after_available=20, before_reserved=0, after_reserved=4,
                ),
            ]
        )
        db.commit()

        # Verify unique constraint prevents double stock deduction movement for same shipment item
        with pytest.raises(IntegrityError):
            db.add(
                InventoryFulfilmentMovement(
                    id=uuid4(), inventory_id=inv.id, purchase_order_item_id=po_item.id,
                    shipment_item_id=ship_item.id, actor_user_id=user.id,
                    movement_type=InventoryMovementType.RESERVE_FOR_SHIPMENT,
                    quantity=4, before_available=20, after_available=20, before_reserved=4, after_reserved=8,
                )
            )
            db.commit()
        db.rollback()
    engine.dispose()
