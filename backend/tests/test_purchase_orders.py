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
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.models import Base, Organization, Part, Quotation, User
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
def po_env() -> Generator[dict[str, object], None, None]:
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
            address="MIHAN Gate 1", city="Nagpur", state="MH", country="India",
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
        db.commit()

        env_data = {
            "session_local": SessionLocal,
            "sup1_id": str(sup1.id),
            "part_id": str(part.id),
            "buyer_token": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "sup1_token": create_access_token(s1_u.id, sup1.id, UserRole.ORG_ADMIN.value),
            "out_token": create_access_token(o_u.id, outsider.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **env_data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_full_purchase_order_lifecycle_idempotency_and_rbac(po_env: dict[str, object]) -> None:
    client = cast(TestClient, po_env["client"])
    buyer_token = cast(str, po_env["buyer_token"])
    sup1_token = cast(str, po_env["sup1_token"])
    out_token = cast(str, po_env["out_token"])

    # Buyer RFQ + Supplier Quotation + Winner Selection
    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "part_id": po_env["part_id"],
            "required_quantity": 4,
            "targets": [{"supplier_organization_id": po_env["sup1_id"]}],
            "send_immediately": True,
        },
    ).json()["id"]
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    q_id = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "400.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 2, "valid_until": future},
    ).json()["id"]
    client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q_id},
    )

    # Supplier cannot create a PO for the buyer
    assert client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"quotation_id": q_id},
    ).status_code == 403

    # Buyer creates PO as DRAFT with idempotency key
    po_payload = {
        "quotation_id": q_id,
        "submit_immediately": False,
        "idempotency_key": "po-idem-100",
    }
    r_po = client.post("/api/v1/purchase-orders", headers={"Authorization": f"Bearer {buyer_token}"}, json=po_payload)
    assert r_po.status_code == 201, r_po.text
    po = r_po.json()
    assert po["status"] == "DRAFT"
    assert Decimal(str(po["total_amount"])) == Decimal("1600.00")
    po_id = po["id"]

    # Idempotent retry returns exact same PO
    r_dup = client.post("/api/v1/purchase-orders", headers={"Authorization": f"Bearer {buyer_token}"}, json=po_payload)
    assert r_dup.status_code == 201
    assert r_dup.json()["id"] == po_id

    # Second PO against same active quotation (different idempotency key) blocked with 409
    assert client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q_id, "idempotency_key": "po-idem-other"},
    ).status_code == 409

    # Outsider gets 403
    assert client.get(f"/api/v1/purchase-orders/{po_id}", headers={"Authorization": f"Bearer {out_token}"}).status_code == 403

    # Controlled state machine transitions + role checks:
    # Buyer submits DRAFT -> SUBMITTED
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "SUBMITTED"},
    ).status_code == 403
    r_sub = client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"target_status": "SUBMITTED"},
    )
    assert r_sub.status_code == 200 and r_sub.json()["status"] == "SUBMITTED"

    # Buyer cannot jump SUBMITTED -> SHIPPED or SUBMITTED -> ACKNOWLEDGED
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"target_status": "ACKNOWLEDGED"},
    ).status_code == 403
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "SHIPPED"},
    ).status_code == 409

    # Supplier: SUBMITTED -> ACKNOWLEDGED -> PROCESSING -> SHIPPED
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "ACKNOWLEDGED"},
    ).json()["status"] == "ACKNOWLEDGED"
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "PROCESSING"},
    ).json()["status"] == "PROCESSING"
    r_ship = client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"target_status": "SHIPPED", "carrier_name": "BlueDart Freight", "shipping_reference": "BD-998877"},
    )
    assert r_ship.status_code == 200
    assert r_ship.json()["shipping_reference"] == "BD-998877"

    # Buyer cannot CANCEL after SHIPPED
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"target_status": "CANCELLED", "reason": "Too late"},
    ).status_code == 409

    # Buyer confirms DELIVERED -> COMPLETED
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"target_status": "DELIVERED"},
    ).json()["status"] == "DELIVERED"
    r_done = client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"target_status": "COMPLETED"},
    )
    assert r_done.status_code == 200
    done_data = r_done.json()
    assert done_data["status"] == "COMPLETED"
    assert len(done_data["events"]) == 7

    # Terminal state blocks further changes
    assert client.post(
        f"/api/v1/purchase-orders/{po_id}/transition",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"target_status": "CANCELLED"},
    ).status_code == 409


def test_cannot_create_po_from_expired_or_rejected_quote(po_env: dict[str, object]) -> None:
    client = cast(TestClient, po_env["client"])
    buyer_token = cast(str, po_env["buyer_token"])
    sup1_token = cast(str, po_env["sup1_token"])

    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "part_id": po_env["part_id"],
            "required_quantity": 2,
            "targets": [{"supplier_organization_id": po_env["sup1_id"]}],
            "send_immediately": True,
        },
    ).json()["id"]
    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    q_id = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "300.00", "currency": "INR", "offered_quantity": 2, "lead_time_days": 1, "valid_until": future},
    ).json()["id"]

    SessionLocal = po_env["session_local"]
    with SessionLocal() as db:  # type: ignore[operator]
        q_row = db.get(Quotation, UUID(q_id))
        assert q_row is not None
        q_row.valid_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    assert client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q_id},
    ).status_code == 409
