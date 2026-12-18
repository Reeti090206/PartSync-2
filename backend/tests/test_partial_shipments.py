from collections.abc import Generator
from datetime import datetime, timezone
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
def partial_env() -> Generator[dict[str, object], None, None]:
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
        buyer = Organization(
            id=uuid4(), name="Alpha", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="MIHAN", city="Nagpur", state="MH", country="India", latitude=21.05, longitude=79.04,
            location="POINT(79.04 21.05)", contact_email="a@example.com",
        )
        sup = Organization(
            id=uuid4(), name="Butibori", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori", city="Nagpur", state="MH", country="India", latitude=20.92, longitude=79.00,
            location="POINT(79.00 20.92)", contact_email="s@example.com",
        )
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s_u = User(id=uuid4(), organization_id=sup.id, email="s@a.com", password_hash="x", full_name="S", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing", category="Bearings")
        db.add_all([buyer, sup, b_u, s_u, part])
        db.commit()

        data = {
            "sup_id": str(sup.id),
            "part_id": str(part.id),
            "b_tok": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "s_tok": create_access_token(s_u.id, sup.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **data}

    app.dependency_overrides.clear()
    engine.dispose()


def _create_ack_po(client: TestClient, b_tok: str, s_tok: str, sup_id: str, part_id: str, qty: int) -> str:
    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "supplier_organization_id": sup_id,
            "part_id": part_id,
            "quantity": qty,
            "unit_price": "100.00",
            "submit_immediately": True,
        },
    ).json()["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/transition", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "ACKNOWLEDGED"})
    return po_id


def test_multiple_partial_shipments_backorder_cancellation_and_full_fulfilment(partial_env: dict[str, object]) -> None:
    client = cast(TestClient, partial_env["client"])
    b_tok = cast(str, partial_env["b_tok"])
    s_tok = cast(str, partial_env["s_tok"])

    po_id = _create_ack_po(client, b_tok, s_tok, cast(str, partial_env["sup_id"]), cast(str, partial_env["part_id"]), 100)

    # Shipment 1: 40 units dispatched and delivered -> PO must remain PARTIALLY_FULFILLED (40%), NOT FULFILLED!
    s1 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 40}], "dispatch_immediately": True},
    ).json()["id"]
    client.post(f"/api/v1/shipments/{s1}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "IN_TRANSIT"})
    client.post(f"/api/v1/shipments/{s1}/confirm-delivery", headers={"Authorization": f"Bearer {b_tok}"}, json={"recipient_name": "Dock 1"})

    f1 = client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()
    assert f1["fulfilment_status"] == "PARTIALLY_FULFILLED"
    assert f1["po_status"] != "DELIVERED"
    assert f1["total_delivered_quantity"] == 40
    assert f1["total_outstanding_quantity"] == 60
    assert f1["backordered_quantity"] == 60
    assert f1["is_backordered"] is True
    assert f1["fulfilment_percentage"] == 40.0

    # Shipment 2: 35 units dispatched -> 25 remaining
    s2 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 35}], "dispatch_immediately": True},
    ).json()["id"]

    # Attempting to ship 26 (> 25 remaining) blocked with 409
    assert client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 26}]},
    ).status_code == 409

    # Shipment 3: 25 units created (pre-dispatch) then cancelled -> 25 units cleanly restored to outstanding
    s3 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 25}], "dispatch_immediately": False},
    ).json()["id"]
    assert client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()["total_outstanding_quantity"] == 0

    client.post(f"/api/v1/shipments/{s3}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "CANCELLED", "description": "Truck swap"})
    f_after_cancel = client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()
    assert f_after_cancel["total_outstanding_quantity"] == 25
    assert len(f_after_cancel["shipments"]) == 3  # cancelled shipment history preserved

    # Shipment 4 fulfills the final 25 units; Shipment 2 + Shipment 4 both delivered -> 100% FULFILLED
    s4 = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 25}], "dispatch_immediately": True},
    ).json()["id"]
    for sid in (s2, s4):
        client.post(f"/api/v1/shipments/{sid}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "IN_TRANSIT"})
        client.post(f"/api/v1/shipments/{sid}/confirm-delivery", headers={"Authorization": f"Bearer {b_tok}"}, json={"recipient_name": "Dock 2"})

    f_final = client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()
    assert f_final["fulfilment_status"] == "FULFILLED"
    assert f_final["po_status"] == "DELIVERED"
    assert f_final["total_delivered_quantity"] == 100
    assert f_final["total_outstanding_quantity"] == 0
    assert f_final["is_fully_fulfilled"] is True
    assert f_final["fulfilment_percentage"] == 100.0


def test_single_shipment_and_explicit_backorder_cancellation(partial_env: dict[str, object]) -> None:
    client = cast(TestClient, partial_env["client"])
    b_tok = cast(str, partial_env["b_tok"])
    s_tok = cast(str, partial_env["s_tok"])

    # Single-shipment full fulfilment
    po_single = _create_ack_po(client, b_tok, s_tok, cast(str, partial_env["sup_id"]), cast(str, partial_env["part_id"]), 10)
    s_only = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_single, "items": [{"quantity": 10}], "dispatch_immediately": True},
    ).json()["id"]
    client.post(f"/api/v1/shipments/{s_only}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "IN_TRANSIT"})
    client.post(f"/api/v1/shipments/{s_only}/confirm-delivery", headers={"Authorization": f"Bearer {b_tok}"}, json={"recipient_name": "Lead"})
    assert client.get(f"/api/v1/purchase-orders/{po_single}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()["fulfilment_status"] == "FULFILLED"

    # Explicit backorder cancellation closes remaining 15 after 25 delivered
    po_bo = _create_ack_po(client, b_tok, s_tok, cast(str, partial_env["sup_id"]), cast(str, partial_env["part_id"]), 40)
    s_part = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_bo, "items": [{"quantity": 25}], "dispatch_immediately": True},
    ).json()["id"]
    client.post(f"/api/v1/shipments/{s_part}/status", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "IN_TRANSIT"})
    client.post(f"/api/v1/shipments/{s_part}/confirm-delivery", headers={"Authorization": f"Bearer {b_tok}"}, json={"recipient_name": "Lead"})

    res_bo = client.post(
        f"/api/v1/purchase-orders/{po_bo}/cancel-backorder",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"cancel_quantity": 15, "reason": "No longer needed"},
    )
    assert res_bo.status_code == 200, res_bo.text
    bo_data = res_bo.json()
    assert bo_data["total_cancelled_quantity"] == 15
    assert bo_data["total_outstanding_quantity"] == 0
    assert bo_data["fulfilment_status"] == "FULFILLED"
