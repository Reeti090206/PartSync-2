from collections.abc import Generator
from datetime import datetime, timezone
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
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.models import Base, Organization, Part, User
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
def notif_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _conn_record) -> None:
        dbapi_connection.cursor().execute("PRAGMA foreign_keys=ON")
        dbapi_connection.create_function("AsBinary", 1, lambda x: x)
        dbapi_connection.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_connection.create_function("ST_AsEWKB", 1, lambda x: x)

    for model in (Organization, User, Part):
        @event.listens_for(model, "before_insert")
        def _ts(_m, _c, t) -> None:
            now = datetime.now(timezone.utc)
            for col in ("created_at", "updated_at"):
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
            id=uuid4(), name="Buyer Factory", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="Nagpur", city="Nagpur", state="MH", country="India", latitude=21.1, longitude=79.0,
            location="POINT(79.0 21.1)", contact_email="b@example.com",
        )
        sup = Organization(
            id=uuid4(), name="Supplier Corp", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Mumbai", city="Mumbai", state="MH", country="India", latitude=19.0, longitude=72.8,
            location="POINT(72.8 19.0)", contact_email="s@example.com",
        )
        outsider = Organization(
            id=uuid4(), name="Outsider", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Pune", city="Pune", state="MH", country="India", latitude=18.5, longitude=73.8,
            location="POINT(73.8 18.5)", contact_email="o@example.com",
        )
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@n.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s_u = User(id=uuid4(), organization_id=sup.id, email="s@n.com", password_hash="x", full_name="S", role=UserRole.ORG_ADMIN)
        o_u = User(id=uuid4(), organization_id=outsider.id, email="o@n.com", password_hash="x", full_name="O", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing", category="Bearings")
        db.add_all([buyer, sup, outsider, b_u, s_u, o_u, part])
        db.commit()

        data = {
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


def _list_notif_types(client: TestClient, token: str) -> list[dict]:
    resp = client.get("/api/v1/notifications?page=1&page_size=50", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    return resp.json()["items"]


def test_shipment_lifecycle_notifications_deduplication_and_isolation(notif_env: dict[str, object]) -> None:
    client = cast(TestClient, notif_env["client"])
    b_tok = cast(str, notif_env["b_tok"])
    s_tok = cast(str, notif_env["s_tok"])
    o_tok = cast(str, notif_env["o_tok"])

    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "supplier_organization_id": notif_env["sup_id"],
            "part_id": notif_env["part_id"],
            "quantity": 4,
            "unit_price": "250.00",
            "submit_immediately": True,
        },
    ).json()["id"]
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"target_status": "ACKNOWLEDGED"},
    ).status_code == 200

    # Create shipment with idempotency key
    create_res = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 4}], "idempotency_key": "notif-create-1"},
    )
    assert create_res.status_code == 201
    ship_id = create_res.json()["id"]

    # Retry idempotent create
    assert client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 4}], "idempotency_key": "notif-create-1"},
    ).status_code == 201

    buyer_notifs = [n for n in _list_notif_types(client, b_tok) if n["reference_id"] == ship_id]
    assert [n["notification_type"] for n in buyer_notifs] == ["SHIPMENT_CREATED"]
    assert buyer_notifs[0]["reference_type"] == "SHIPMENT"

    # Dispatch
    assert client.post(
        f"/api/v1/shipments/{ship_id}/dispatch",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"notes": "Leaving warehouse"},
    ).status_code == 200

    # Transit milestones + idempotent retry on IN_TRANSIT
    for st, key in [
        ("IN_TRANSIT", "ev-t1"),
        ("IN_TRANSIT", "ev-t1"),
        ("DELAYED", "ev-d1"),
        ("IN_TRANSIT", "ev-t2"),
        ("OUT_FOR_DELIVERY", "ev-o1"),
    ]:
        assert client.post(
            f"/api/v1/shipments/{ship_id}/status",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={"target_status": st, "idempotency_key": key},
        ).status_code == 200

    # Buyer confirms POD
    assert client.post(
        f"/api/v1/shipments/{ship_id}/confirm-delivery",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"recipient_name": "Plant Receiver", "verified_condition": True},
    ).status_code == 200

    buyer_ship_notifs = [n for n in _list_notif_types(client, b_tok) if n["reference_id"] == ship_id]
    buyer_types = [n["notification_type"] for n in buyer_ship_notifs]
    assert set(buyer_types) == {
        "SHIPMENT_CREATED",
        "SHIPMENT_DISPATCHED",
        "SHIPMENT_IN_TRANSIT",
        "SHIPMENT_DELAYED",
        "SHIPMENT_OUT_FOR_DELIVERY",
        "SHIPMENT_DELIVERED",
    }
    # No duplicate IN_TRANSIT notifications even after replay/retry
    assert buyer_types.count("SHIPMENT_IN_TRANSIT") == 1

    supplier_ship_notifs = [n for n in _list_notif_types(client, s_tok) if n["reference_id"] == ship_id]
    assert [n["notification_type"] for n in supplier_ship_notifs] == ["SHIPMENT_POD_CONFIRMED"]

    # Outsider sees zero shipment notifications
    outsider_ship_notifs = [n for n in _list_notif_types(client, o_tok) if n["reference_id"] == ship_id]
    assert outsider_ship_notifs == []
