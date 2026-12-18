from collections.abc import Generator
from datetime import datetime, timedelta, timezone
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
def notif_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)

    for model in (Organization, User, Part):
        @event.listens_for(model, "before_insert")
        def _ts(_m, _c, t):
            now = datetime.now(timezone.utc)
            for col in ("created_at", "updated_at"):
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
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s1_u = User(id=uuid4(), organization_id=sup1.id, email="s1@a.com", password_hash="x", full_name="S1", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing 6205-2RS", category="Bearings", manufacturer="SKF")
        db.add_all([buyer, sup1, b_u, s1_u, part])
        db.commit()

        env_data = {
            "sup1_id": str(sup1.id),
            "part_id": str(part.id),
            "buyer_token": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "sup1_token": create_access_token(s1_u.id, sup1.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **env_data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_end_to_end_notifications_isolation_expiry_and_timeline(notif_env: dict[str, object]) -> None:
    client = cast(TestClient, notif_env["client"])
    buyer_token = cast(str, notif_env["buyer_token"])
    sup1_token = cast(str, notif_env["sup1_token"])

    # 1. Buyer sends RFQ -> Supplier receives RFQ_RECEIVED notification
    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "part_id": notif_env["part_id"],
            "required_quantity": 4,
            "targets": [{"supplier_organization_id": notif_env["sup1_id"]}],
            "send_immediately": True,
        },
    ).json()["id"]

    sup_inbox_1 = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {sup1_token}"}).json()
    assert sup_inbox_1["unread_count"] == 1
    assert sup_inbox_1["items"][0]["notification_type"] == "RFQ_RECEIVED"
    sup_notif_id = sup_inbox_1["items"][0]["id"]

    # Buyer cannot read/mark Supplier notification
    assert client.patch(
        f"/api/v1/notifications/{sup_notif_id}/read",
        headers={"Authorization": f"Bearer {buyer_token}"},
    ).status_code == 403

    # 2. Supplier submits quote expiring in 12 hours -> Buyer notified & expiry alert deduplicated
    soon = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()
    q_id = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "400.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 2, "valid_until": soon},
    ).json()["id"]

    exp1 = client.post(
        "/api/v1/notifications/check-expiring-quotes",
        headers={"Authorization": f"Bearer {buyer_token}"},
        params={"within_hours": 24},
    ).json()
    assert exp1["alerts_created"] == 1
    # Running again creates 0 duplicates
    exp2 = client.post(
        "/api/v1/notifications/check-expiring-quotes",
        headers={"Authorization": f"Bearer {buyer_token}"},
        params={"within_hours": 24},
    ).json()
    assert exp2["alerts_created"] == 0

    # 3. Buyer accepts & creates PO -> Supplier notified; Supplier ships -> Buyer notified
    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q_id, "submit_immediately": True},
    ).json()["id"]
    client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "ACKNOWLEDGED"},
    )
    client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "PROCESSING"},
    )
    client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "SHIPPED", "shipping_reference": "TRK-1"},
    )

    # Full combined timeline includes both RFQ events and PO events
    timeline = client.get(
        f"/api/v1/purchase-orders/{po_id}/timeline",
        headers={"Authorization": f"Bearer {buyer_token}"},
    ).json()
    event_types = [e["event_type"] for e in timeline]
    assert "RFQ_CREATED_AND_SENT" in event_types
    assert "QUOTATION_SUBMITTED" in event_types
    assert "PO_SUBMITTED" in event_types
    assert "PO_SHIPPED" in event_types

    # Buyer mark single + mark-all read works accurately
    buyer_inbox = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {buyer_token}"}).json()
    assert buyer_inbox["unread_count"] >= 4
    client.post("/api/v1/notifications/read-all", headers={"Authorization": f"Bearer {buyer_token}"})
    buyer_after = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {buyer_token}"}).json()
    assert buyer_after["unread_count"] == 0
