from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event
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
from app.db.models import Base, Inventory, Organization, Part, PurchaseOrderItem, User
from app.db.session import get_db
from app.main import app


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
def ship_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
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
        buyer = Organization(
            id=uuid4(), name="Alpha Buyer", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="MIHAN", city="Nagpur", state="MH", country="India",
            latitude=21.0595, longitude=79.0480, location="POINT(79.0480 21.0595)",
            contact_email="a@example.com", is_discoverable=False,
        )
        sup1 = Organization(
            id=uuid4(), name="Butibori Sup", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori", city="Nagpur", state="MH", country="India",
            latitude=20.92, longitude=79.005, location="POINT(79.005 20.92)",
            contact_email="s1@example.com", is_discoverable=True,
        )
        outsider = Organization(
            id=uuid4(), name="Outsider Org", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Pune", city="Pune", state="MH", country="India",
            latitude=18.52, longitude=73.85, location="POINT(73.85 18.52)",
            contact_email="o@example.com", is_discoverable=True,
        )
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s1_u = User(id=uuid4(), organization_id=sup1.id, email="s1@a.com", password_hash="x", full_name="S1", role=UserRole.ORG_ADMIN)
        o_u = User(id=uuid4(), organization_id=outsider.id, email="o@a.com", password_hash="x", full_name="O", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing 6205-2RS", category="Bearings", manufacturer="SKF")
        db.add_all([buyer, sup1, outsider, b_u, s1_u, o_u, part])
        db.flush()

        inv1 = Inventory(
            id=uuid4(), organization_id=sup1.id, part_id=part.id,
            original_name="SKF 6205-2RS", available_quantity=20, reserved_quantity=0,
            unit_price=Decimal("400.00"), condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add(inv1)
        db.commit()

        env_data = {
            "session_local": SessionLocal,
            "sup1_id": str(sup1.id),
            "part_id": str(part.id),
            "inv1_id": str(inv1.id),
            "buyer_token": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "sup1_token": create_access_token(s1_u.id, sup1.id, UserRole.ORG_ADMIN.value),
            "out_token": create_access_token(o_u.id, outsider.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **env_data}

    app.dependency_overrides.clear()
    engine.dispose()


def _create_acknowledged_po(
    client: TestClient,
    buyer_tok: str,
    sup_tok: str,
    sup_id: str,
    part_id: str,
    inv_id: str,
    qty: int = 10,
) -> tuple[str, str]:
    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_tok}"},
        json={
            "part_id": part_id,
            "required_quantity": qty,
            "targets": [{"supplier_organization_id": sup_id, "source_inventory_id": inv_id}],
            "send_immediately": True,
        },
    ).json()["id"]
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    q_id = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup_tok}"},
        json={"source_inventory_id": inv_id, "unit_price": "400.00", "currency": "INR", "offered_quantity": qty, "lead_time_days": 2, "valid_until": future},
    ).json()["id"]
    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {buyer_tok}"},
        json={"quotation_id": q_id, "submit_immediately": True},
    ).json()["id"]
    return rfq_id, po_id


def test_shipment_creation_idempotency_dispatch_and_validation(ship_env: dict[str, object]) -> None:
    client = cast(TestClient, ship_env["client"])
    buyer_tok = cast(str, ship_env["buyer_token"])
    sup_tok = cast(str, ship_env["sup1_token"])
    out_tok = cast(str, ship_env["out_token"])

    _, po_id = _create_acknowledged_po(
        client, buyer_tok, sup_tok,
        cast(str, ship_env["sup1_id"]),
        cast(str, ship_env["part_id"]),
        cast(str, ship_env["inv1_id"]),
        qty=10,
    )

    # Cannot ship SUBMITTED PO before supplier acknowledges
    assert client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {sup_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 4}]},
    ).status_code == 409

    # Acknowledge PO -> now appears in eligible POs
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup_tok}"},
        json={"target_status": "ACKNOWLEDGED"},
    ).status_code == 200

    elig = client.get("/api/v1/logistics/eligible-purchase-orders", headers={"Authorization": f"Bearer {sup_tok}"}).json()
    assert elig["total"] == 1
    assert elig["items"][0]["total_outstanding_quantity"] == 10
    po_item_id = elig["items"][0]["items"][0]["id"]

    # Buyer cannot create shipment
    assert client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {buyer_tok}"},
        json={"purchase_order_id": po_id, "items": [{"purchase_order_item_id": po_item_id, "quantity": 4}]},
    ).status_code == 403

    # Over-quantity fails with 409
    assert client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {sup_tok}"},
        json={"purchase_order_id": po_id, "items": [{"purchase_order_item_id": po_item_id, "quantity": 11}]},
    ).status_code == 409

    # Wrong PO item fails with 422
    assert client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {sup_tok}"},
        json={"purchase_order_id": po_id, "items": [{"purchase_order_item_id": str(uuid4()), "quantity": 2}]},
    ).status_code == 422

    # Create shipment of 4 units with idempotency_key
    create_payload = {
        "purchase_order_id": po_id,
        "items": [{"purchase_order_item_id": po_item_id, "quantity": 4}],
        "carrier_name": "BlueDart Freight",
        "carrier_tracking_number": "BD-1001",
        "idempotency_key": "ship-create-001",
    }
    r1 = client.post("/api/v1/shipments", headers={"Authorization": f"Bearer {sup_tok}"}, json=create_payload)
    assert r1.status_code == 201, r1.text
    s1 = r1.json()
    assert s1["status"] == "CREATED"
    assert s1["tracking_number"].startswith("PS-TRK-")
    assert len(s1["tracking_events"]) == 1
    assert len(s1["milestones"]) == 1

    # Idempotent retry returns exact same shipment without double-reserving stock
    r_dup = client.post("/api/v1/shipments", headers={"Authorization": f"Bearer {sup_tok}"}, json=create_payload)
    assert r_dup.status_code == 201
    assert r_dup.json()["id"] == s1["id"]

    SessionLocal = ship_env["session_local"]
    with SessionLocal() as db:  # type: ignore[operator]
        inv_row = db.get(Inventory, UUID(cast(str, ship_env["inv1_id"])))
        assert inv_row is not None
        assert inv_row.available_quantity == 20
        assert inv_row.reserved_quantity == 4

    # Outsider gets 403 on shipment & PO fulfilment
    assert client.get(f"/api/v1/shipments/{s1['id']}", headers={"Authorization": f"Bearer {out_tok}"}).status_code == 403
    assert client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {out_tok}"}).status_code == 403

    # Buyer can view shipment, cannot dispatch it
    assert client.get(f"/api/v1/shipments/{s1['id']}", headers={"Authorization": f"Bearer {buyer_tok}"}).status_code == 200
    assert client.post(f"/api/v1/shipments/{s1['id']}/dispatch", headers={"Authorization": f"Bearer {buyer_tok}"}).status_code == 403

    # Supplier dispatches shipment -> stock deducts cleanly (avail: 20->16, res: 4->0)
    r_disp = client.post(
        f"/api/v1/shipments/{s1['id']}/dispatch",
        headers={"Authorization": f"Bearer {sup_tok}"},
        json={"location_text": "Butibori Hub", "notes": "Handed to carrier"},
    )
    assert r_disp.status_code == 200, r_disp.text
    disp = r_disp.json()
    assert disp["status"] == "DISPATCHED"
    assert disp["dispatched_at"] is not None
    assert len(disp["tracking_events"]) == 2

    with SessionLocal() as db:  # type: ignore[operator]
        inv_after = db.get(Inventory, UUID(cast(str, ship_env["inv1_id"])))
        assert inv_after is not None
        assert inv_after.available_quantity == 16
        assert inv_after.reserved_quantity == 0
        pi_row = db.get(PurchaseOrderItem, UUID(po_item_id))
        assert pi_row is not None
        assert pi_row.allocated_quantity == 0
        assert pi_row.shipped_quantity == 4
        assert pi_row.outstanding_quantity == 6
