from collections.abc import Generator
from datetime import datetime, timezone
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import InventoryVerificationStatus, OrgType, PartCondition, UserRole, VerificationStatus
from app.db.models import Base, Inventory, Organization, Part, User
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
        table.indexes = {
            idx
            for idx in table.indexes
            if not any(kw in str(idx.dialect_options.get("postgresql_using", "")).lower() for kw in ("gin", "gist"))
        }


@pytest.fixture()
def phase7_e2e_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec) -> None:
        dbapi_conn.cursor().execute("PRAGMA foreign_keys=ON")
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)

    for model in (Organization, User, Part, Inventory):
        @event.listens_for(model, "before_insert")
        def _ts(_m, _c, t) -> None:
            now = datetime.now(timezone.utc)
            for col in ("created_at", "updated_at", "last_verified_at"):
                if hasattr(t, col) and getattr(t, col) is None:
                    setattr(t, col, now)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def _override_db() -> Generator[Session, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db

    with TestingSession() as db:
        buyer = Organization(
            id=uuid4(), name="Factory Alpha", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="MIHAN SEZ", city="Nagpur", state="MH", country="India", latitude=21.05, longitude=79.05,
            location="POINT(79.05 21.05)", contact_email="alpha@example.com",
        )
        sup = Organization(
            id=uuid4(), name="Industrial Supplies", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori MIDC", city="Nagpur", state="MH", country="India", latitude=20.93, longitude=78.99,
            location="POINT(78.99 20.93)", contact_email="sup@example.com",
        )
        outsider = Organization(
            id=uuid4(), name="Outsider Corp", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Pune", city="Pune", state="MH", country="India", latitude=18.52, longitude=73.85,
            location="POINT(73.85 18.52)", contact_email="outsider@example.com",
        )
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@e2e.com", password_hash="x", full_name="Buyer", role=UserRole.ORG_ADMIN)
        s_u = User(id=uuid4(), organization_id=sup.id, email="s@e2e.com", password_hash="x", full_name="Supplier", role=UserRole.ORG_ADMIN)
        o_u = User(id=uuid4(), organization_id=outsider.id, email="o@e2e.com", password_hash="x", full_name="Outsider", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Deep Groove Ball Bearing 6205-2RS", category="Bearings")
        inv = Inventory(
            id=uuid4(), organization_id=sup.id, part_id=part.id,
            original_name="SKF 6205-2RS", available_quantity=10, reserved_quantity=0,
            unit_price=Decimal("420.00"), currency="INR", condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add_all([buyer, sup, outsider, b_u, s_u, o_u, part, inv])
        db.commit()

        data = {
            "Session": TestingSession,
            "inv_id": inv.id,
            "sup_id": str(sup.id),
            "part_id": str(part.id),
            "b_tok": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "s_tok": create_access_token(s_u.id, sup.id, UserRole.ORG_ADMIN.value),
            "o_tok": create_access_token(o_u.id, outsider.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_complete_phase7_logistics_fulfilment_e2e_journey(phase7_e2e_env: dict[str, object]) -> None:
    client = cast(TestClient, phase7_e2e_env["client"])
    SessionLocal = cast(sessionmaker, phase7_e2e_env["Session"])
    inv_id = phase7_e2e_env["inv_id"]
    b_tok = cast(str, phase7_e2e_env["b_tok"])
    s_tok = cast(str, phase7_e2e_env["s_tok"])
    o_tok = cast(str, phase7_e2e_env["o_tok"])

    # 1. Buyer creates & submits direct PO for 6 units linked via catalog part/supplier; supplier acknowledges
    po_res = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "supplier_organization_id": phase7_e2e_env["sup_id"],
            "part_id": phase7_e2e_env["part_id"],
            "quantity": 6,
            "unit_price": "420.00",
            "delivery_city": "Nagpur",
            "delivery_address": "MIHAN Sector 4",
            "submit_immediately": True,
        },
    )
    assert po_res.status_code == 201
    po_id = po_res.json()["id"]
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "ACKNOWLEDGED"},
    ).status_code == 200

    # Attach source_inventory_id to PO item line for full stock reconciliation verification
    with SessionLocal() as db:
        from sqlalchemy import select
        from app.modules.procurement_network.models import PurchaseOrderItem
        item = db.execute(select(PurchaseOrderItem).where(PurchaseOrderItem.purchase_order_id == UUID_FROM(po_id))).scalar_one()
        item.source_inventory_id = inv_id
        db.commit()

    # 2. Eligible POs list shows PO with 6 outstanding
    elig = client.get("/api/v1/logistics/eligible-purchase-orders", headers={"Authorization": f"Bearer {s_tok}"})
    assert elig.status_code == 200
    assert any(x["purchase_order_id"] == po_id and x["total_outstanding_quantity"] == 6 for x in elig.json()["items"])

    # 3. Partial Shipment 1 for 4 units (reserved, not yet dispatched)
    s1_res = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 4}], "carrier_code": "INTERNAL", "idempotency_key": "e2e-s1"},
    )
    assert s1_res.status_code == 201
    s1_id = s1_res.json()["id"]
    # Stock: available stays 10, reserved 0->4 (free=6)
    with SessionLocal() as db:
        inv = db.get(Inventory, inv_id)
        assert inv is not None and inv.available_quantity == 10 and inv.reserved_quantity == 4 and inv.free_quantity == 6

    # 4. Dispatch Shipment 1 + transit progression + manual checkpoint
    assert client.post(f"/api/v1/shipments/{s1_id}/dispatch", headers={"Authorization": f"Bearer {s_tok}"}, json={}).status_code == 200
    with SessionLocal() as db:
        inv = db.get(Inventory, inv_id)
        assert inv is not None and inv.available_quantity == 6 and inv.reserved_quantity == 0

    for st in ("PICKED_UP", "IN_TRANSIT", "OUT_FOR_DELIVERY"):
        assert client.post(
            f"/api/v1/shipments/{s1_id}/status",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={"target_status": st, "location_text": "Nagpur Ring Road"},
        ).status_code == 200
    assert client.post(
        f"/api/v1/shipments/{s1_id}/tracking-events",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"description": "Arrived at MIHAN Gate 2", "location_text": "MIHAN Gate 2"},
    ).status_code == 200

    # Buyer confirms POD for Shipment 1 (includes safe proof_storage_key; never returned raw)
    pod1 = client.post(
        f"/api/v1/shipments/{s1_id}/confirm-delivery",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "recipient_name": "Plant Storekeeper",
            "proof_reference": "GRN-001",
            "proof_storage_key": "pod/shipments/s1/signed-grn.pdf",
            "verified_condition": True,
        },
    )
    assert pod1.status_code == 200
    pod_data = pod1.json()["delivery_confirmation"]
    assert pod_data["has_proof_document"] is True
    assert "proof_storage_key" not in pod_data

    # PO is now PARTIALLY_FULFILLED with 2 backordered units
    fulf1 = client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()
    assert fulf1["fulfilment_status"] == "PARTIALLY_FULFILLED"
    assert fulf1["backordered_quantity"] == 2
    assert fulf1["is_backordered"] is True

    # 5. Shipment 2 for remaining 2 units with immediate dispatch, exception report & resolution, then Buyer POD
    s2_res = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={
            "purchase_order_id": po_id,
            "items": [{"quantity": 2}],
            "carrier_code": "MANUAL_EXTERNAL",
            "carrier_tracking_number": "EXT-7788",
            "dispatch_immediately": True,
            "idempotency_key": "e2e-s2",
        },
    )
    assert s2_res.status_code == 201
    s2_id = s2_res.json()["id"]
    with SessionLocal() as db:
        inv = db.get(Inventory, inv_id)
        assert inv is not None and inv.available_quantity == 4 and inv.reserved_quantity == 0

    ex_res = client.post(
        f"/api/v1/shipments/{s2_id}/exceptions",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"exception_type": "DELAYED", "severity": "MEDIUM", "description": "Heavy rain delay", "update_shipment_status": True},
    )
    assert ex_res.status_code == 201
    exc_id = ex_res.json()["exceptions"][0]["id"]
    assert client.post(
        f"/api/v1/shipments/{s2_id}/exceptions/{exc_id}/resolve",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"status": "RESOLVED", "resolution_notes": "Cleared delay, dispatched last mile"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/shipments/{s2_id}/status",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "IN_TRANSIT"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/shipments/{s2_id}/confirm-delivery",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"recipient_name": "Plant Storekeeper", "verified_condition": True},
    ).status_code == 200

    # PO is now FULFILLED & DELIVERED
    fulf2 = client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()
    assert fulf2["fulfilment_status"] == "FULFILLED"
    assert fulf2["is_fully_fulfilled"] is True
    assert fulf2["total_delivered_quantity"] == 6

    # 6. Inventory movement ledger & strict org isolation
    movs = client.get(f"/api/v1/shipments/{s1_id}/inventory-movements", headers={"Authorization": f"Bearer {s_tok}"})
    assert movs.status_code == 200
    assert [m["movement_type"] for m in movs.json()] == ["RESERVE_FOR_SHIPMENT", "STOCK_DISPATCHED"]
    assert client.get(f"/api/v1/shipments/{s1_id}/inventory-movements", headers={"Authorization": f"Bearer {b_tok}"}).status_code == 403
    assert client.get(f"/api/v1/shipments/{s1_id}", headers={"Authorization": f"Bearer {o_tok}"}).status_code == 403
    assert client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {o_tok}"}).status_code == 403

    # Notifications recorded for Buyer and Supplier, isolated from Outsider
    b_notifs = client.get("/api/v1/notifications?page=1&page_size=50", headers={"Authorization": f"Bearer {b_tok}"}).json()["items"]
    s_notifs = client.get("/api/v1/notifications?page=1&page_size=50", headers={"Authorization": f"Bearer {s_tok}"}).json()["items"]
    o_notifs = client.get("/api/v1/notifications?page=1&page_size=50", headers={"Authorization": f"Bearer {o_tok}"}).json()["items"]
    assert any(n["reference_type"] == "SHIPMENT" and n["notification_type"] == "SHIPMENT_DISPATCHED" for n in b_notifs)
    assert any(n["reference_type"] == "SHIPMENT" and n["notification_type"] == "SHIPMENT_POD_CONFIRMED" for n in s_notifs)
    assert all(n["reference_id"] not in {s1_id, s2_id} for n in o_notifs)


def UUID_FROM(val: str):
    from uuid import UUID
    return UUID(val)
