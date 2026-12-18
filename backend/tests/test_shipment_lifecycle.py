from collections.abc import Generator
from datetime import datetime, timezone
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
def life_env() -> Generator[dict[str, object], None, None]:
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
        db.flush()
        inv = Inventory(
            id=uuid4(), organization_id=sup.id, part_id=part.id,
            original_name="SKF 6205-2RS", available_quantity=15, reserved_quantity=0,
            condition=PartCondition.NEW, verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add(inv)
        db.commit()

        data = {
            "session_local": SessionLocal,
            "sup_id": str(sup.id),
            "part_id": str(part.id),
            "inv_id": str(inv.id),
            "b_tok": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "s_tok": create_access_token(s_u.id, sup.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_shipment_status_lifecycle_transitions_idempotency_and_terminal_locks(life_env: dict[str, object]) -> None:
    client = cast(TestClient, life_env["client"])
    b_tok = cast(str, life_env["b_tok"])
    s_tok = cast(str, life_env["s_tok"])

    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "supplier_organization_id": life_env["sup_id"],
            "part_id": life_env["part_id"],
            "quantity": 6,
            "unit_price": "400.00",
            "submit_immediately": True,
        },
    ).json()["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/transition", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "ACKNOWLEDGED"})

    ship_id = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 6}]},
    ).json()["id"]

    # Invalid jump CREATED -> DELIVERED rejected (409)
    assert client.post(
        f"/api/v1/shipments/{ship_id}/status",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "DELIVERED"},
    ).status_code == 409

    # Valid progression through delayed & failed attempt & retry
    for tok, target, idem in [
        (s_tok, "READY_FOR_DISPATCH", "st-1"),
        (s_tok, "DISPATCHED", "st-2"),
        (s_tok, "PICKED_UP", "st-3"),
        (s_tok, "IN_TRANSIT", "st-4"),
        (s_tok, "DELAYED", "st-5"),
        (s_tok, "IN_TRANSIT", "st-6"),
        (s_tok, "OUT_FOR_DELIVERY", "st-7"),
        (s_tok, "DELIVERY_FAILED", "st-8"),
        (s_tok, "OUT_FOR_DELIVERY", "st-9"),
    ]:
        resp = client.post(
            f"/api/v1/shipments/{ship_id}/status",
            headers={"Authorization": f"Bearer {tok}"},
            json={"target_status": target, "idempotency_key": idem},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == target

    # Buyer cannot trigger DELAYED or LOST (403)
    assert client.post(
        f"/api/v1/shipments/{ship_id}/status",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"target_status": "LOST"},
    ).status_code == 403

    # Idempotent replay of st-9 stays OUT_FOR_DELIVERY cleanly
    r_before = client.get(f"/api/v1/shipments/{ship_id}", headers={"Authorization": f"Bearer {b_tok}"}).json()
    cnt_before = len(r_before["tracking_events"])
    r_idem = client.post(
        f"/api/v1/shipments/{ship_id}/status",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "OUT_FOR_DELIVERY", "idempotency_key": "st-9"},
    )
    assert r_idem.status_code == 200
    assert len(r_idem.json()["tracking_events"]) == cnt_before

    # Buyer confirms DELIVERED (from OUT_FOR_DELIVERY)
    r_deliv = client.post(
        f"/api/v1/shipments/{ship_id}/status",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"target_status": "DELIVERED", "description": "Received at MIHAN dock"},
    )
    assert r_deliv.status_code == 200
    assert r_deliv.json()["status"] == "DELIVERED"
    assert r_deliv.json()["actual_delivery_date"] is not None

    # Terminal status locks out further transitions (409)
    assert client.post(
        f"/api/v1/shipments/{ship_id}/status",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "IN_TRANSIT"},
    ).status_code == 409
