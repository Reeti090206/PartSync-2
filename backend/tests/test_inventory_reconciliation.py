from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import (
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    UserRole,
    VerificationStatus,
)
from app.db.models import Base, Inventory, Organization, Part, User
from app.db.session import get_db
from app.main import app
from app.modules.logistics.inventory_reconciliation import build_lock_inventory_statement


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


@pytest.fixture()
def rec_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys=ON")
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)

    for model in (Organization, User, Part, Inventory):
        @event.listens_for(model, "before_insert")
        def _ts(_m, _c, t):
            now = datetime.now(timezone.utc)
            for col in ("created_at", "updated_at", "last_verified_at"):
                if hasattr(t, col) and getattr(t, col) is None:
                    setattr(t, col, now)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override

    with SessionLocal() as db:
        buyer1 = Organization(
            id=uuid4(), name="Buyer 1", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="MIHAN", city="Nagpur", state="MH", country="India", latitude=21.05, longitude=79.04,
            location="POINT(79.04 21.05)", contact_email="b1@example.com",
        )
        buyer2 = Organization(
            id=uuid4(), name="Buyer 2", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="Hingna", city="Nagpur", state="MH", country="India", latitude=21.11, longitude=78.99,
            location="POINT(78.99 21.11)", contact_email="b2@example.com",
        )
        sup = Organization(
            id=uuid4(), name="Butibori", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori", city="Nagpur", state="MH", country="India", latitude=20.92, longitude=79.00,
            location="POINT(79.00 20.92)", contact_email="s@example.com",
        )
        b1_u = User(id=uuid4(), organization_id=buyer1.id, email="b1@a.com", password_hash="x", full_name="B1", role=UserRole.ORG_ADMIN)
        b2_u = User(id=uuid4(), organization_id=buyer2.id, email="b2@a.com", password_hash="x", full_name="B2", role=UserRole.ORG_ADMIN)
        s_u = User(id=uuid4(), organization_id=sup.id, email="s@a.com", password_hash="x", full_name="S", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing", category="Bearings")
        unrelated_part = Part(id=uuid4(), canonical_part_number="6308-2RS", name="Other Bearing", category="Bearings")
        db.add_all([buyer1, buyer2, sup, b1_u, b2_u, s_u, part, unrelated_part])
        db.flush()

        # Supplier has ONLY 10 units free
        inv = Inventory(
            id=uuid4(), organization_id=sup.id, part_id=part.id,
            original_name="SKF 6205-2RS", available_quantity=10, reserved_quantity=0,
            unit_price=Decimal("400.00"), condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        inv_unrelated = Inventory(
            id=uuid4(), organization_id=sup.id, part_id=unrelated_part.id,
            original_name="SKF 6308-2RS", available_quantity=50, reserved_quantity=0,
            condition=PartCondition.NEW, verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add_all([inv, inv_unrelated])
        db.commit()

        data = {
            "session_local": SessionLocal,
            "sup_id": str(sup.id),
            "part_id": str(part.id),
            "inv_id": str(inv.id),
            "inv_unrel_id": str(inv_unrelated.id),
            "b1_tok": create_access_token(b1_u.id, buyer1.id, UserRole.ORG_ADMIN.value),
            "b2_tok": create_access_token(b2_u.id, buyer2.id, UserRole.ORG_ADMIN.value),
            "s_tok": create_access_token(s_u.id, sup.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **data}

    app.dependency_overrides.clear()
    engine.dispose()


def _po_from_quote(client: TestClient, b_tok: str, s_tok: str, sup_id: str, part_id: str, inv_id: str, qty: int) -> str:
    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "part_id": part_id,
            "required_quantity": qty,
            "targets": [{"supplier_organization_id": sup_id, "source_inventory_id": inv_id}],
            "send_immediately": True,
        },
    ).json()["id"]
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    q_id = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"source_inventory_id": inv_id, "unit_price": "400.00", "currency": "INR", "offered_quantity": qty, "lead_time_days": 1, "valid_until": future},
    ).json()["id"]
    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"quotation_id": q_id, "submit_immediately": True},
    ).json()["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/transition", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "ACKNOWLEDGED"})
    return po_id


def test_postgresql_for_update_lock_sql_compilation() -> None:
    stmt = build_lock_inventory_statement(uuid4(), for_update=True)
    sql_text = str(stmt.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in sql_text


def test_double_allocation_prevention_no_double_deduct_and_return_restock_rules(rec_env: dict[str, object]) -> None:
    client = cast(TestClient, rec_env["client"])
    b1_tok = cast(str, rec_env["b1_tok"])
    b2_tok = cast(str, rec_env["b2_tok"])
    s_tok = cast(str, rec_env["s_tok"])
    sup_id = cast(str, rec_env["sup_id"])
    part_id = cast(str, rec_env["part_id"])
    inv_id = cast(str, rec_env["inv_id"])
    SessionLocal = rec_env["session_local"]

    # Two buyers both submit POs for 7 units each when supplier only has 10 total stock!
    # Submitting quotes and POs must NOT deduct/reserve inventory yet.
    po1 = _po_from_quote(client, b1_tok, s_tok, sup_id, part_id, inv_id, 7)
    po2 = _po_from_quote(client, b2_tok, s_tok, sup_id, part_id, inv_id, 7)

    with SessionLocal() as db:  # type: ignore[operator]
        inv_row = db.get(Inventory, UUID(inv_id))
        assert inv_row is not None and inv_row.available_quantity == 10 and inv_row.reserved_quantity == 0

    # Shipment 1 allocates 7 units -> reserved=7, free=3
    ship1 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po1, "items": [{"quantity": 7}], "dispatch_immediately": False},
    ).json()["id"]

    # Competing Shipment 2 trying to allocate 7 units against remaining free=3 MUST fail (409 INSUFFICIENT_FREE_STOCK)
    r_conflict = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po2, "items": [{"quantity": 7}], "dispatch_immediately": False},
    )
    assert r_conflict.status_code == 409

    # Dispatch ship1 -> available drops 10->3, reserved drops 7->0
    client.post(f"/api/v1/shipments/{ship1}/dispatch", headers={"Authorization": f"Bearer {s_tok}"}, json={})
    # POD confirm must NOT deduct stock again!
    client.post(f"/api/v1/shipments/{ship1}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "IN_TRANSIT"})
    client.post(f"/api/v1/shipments/{ship1}/confirm-delivery", headers={"Authorization": f"Bearer {b1_tok}"}, json={"recipient_name": "Dock 1"})

    with SessionLocal() as db:  # type: ignore[operator]
        inv_after = db.get(Inventory, UUID(inv_id))
        inv_unrel = db.get(Inventory, UUID(cast(str, rec_env["inv_unrel_id"])))
        assert inv_after is not None and inv_after.available_quantity == 3 and inv_after.reserved_quantity == 0
        assert inv_unrel is not None and inv_unrel.available_quantity == 50 and inv_unrel.reserved_quantity == 0

    # Buyer cannot inspect supplier inventory ledger (403); supplier sees RESERVE + STOCK_DISPATCHED
    assert client.get(f"/api/v1/shipments/{ship1}/inventory-movements", headers={"Authorization": f"Bearer {b1_tok}"}).status_code == 403
    mvs = client.get(f"/api/v1/shipments/{ship1}/inventory-movements", headers={"Authorization": f"Bearer {s_tok}"}).json()
    assert [m["movement_type"] for m in mvs] == ["RESERVE_FOR_SHIPMENT", "STOCK_DISPATCHED"]

    # Create & dispatch partial shipment of 3 units on po2 -> available=0; post-dispatch cancel WITHOUT confirm_physical_return keeps available=0!
    ship2 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po2, "items": [{"quantity": 3}], "dispatch_immediately": True},
    ).json()["id"]
    with SessionLocal() as db:  # type: ignore[operator]
        inv_zero = db.get(Inventory, UUID(inv_id))
        assert inv_zero is not None and inv_zero.available_quantity == 0

    client.post(
        f"/api/v1/shipments/{ship2}/status",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "CANCELLED", "description": "Lost in transit after dispatch", "confirm_physical_return": False},
    )
    with SessionLocal() as db:  # type: ignore[operator]
        inv_still_zero = db.get(Inventory, UUID(inv_id))
        assert inv_still_zero is not None and inv_still_zero.available_quantity == 0

    # Verify RETURNED with confirm_physical_return=True restores stock safely ONCE on a fresh 2-unit lot
    with SessionLocal() as db:  # type: ignore[operator]
        inv_row = db.get(Inventory, UUID(inv_id))
        assert inv_row is not None
        inv_row.available_quantity = 2
        db.commit()

    po3 = _po_from_quote(client, b1_tok, s_tok, sup_id, part_id, inv_id, 2)
    ship3 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po3, "items": [{"quantity": 2}], "dispatch_immediately": True},
    ).json()["id"]
    client.post(f"/api/v1/shipments/{ship3}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "IN_TRANSIT"})
    client.post(
        f"/api/v1/shipments/{ship3}/status",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "RETURNED", "description": "Returned undamaged to shelf", "confirm_physical_return": True},
    )
    with SessionLocal() as db:  # type: ignore[operator]
        inv_restored = db.get(Inventory, UUID(inv_id))
        assert inv_restored is not None and inv_restored.available_quantity == 2
