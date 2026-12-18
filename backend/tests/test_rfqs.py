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
from app.db.enums import (
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    RequestUrgency,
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
def rfq_env() -> Generator[dict[str, object], None, None]:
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
            id=uuid4(),
            name="Factory Alpha MIHAN",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="MIHAN",
            city="Nagpur",
            state="MH",
            country="India",
            latitude=21.0595,
            longitude=79.0480,
            location="POINT(79.0480 21.0595)",
            contact_email="alpha@mihan.example",
            is_discoverable=False,
        )
        sup1 = Organization(
            id=uuid4(),
            name="Industrial Supplies Butibori",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED,
            address="Butibori",
            city="Nagpur",
            state="MH",
            country="India",
            latitude=20.92,
            longitude=79.005,
            location="POINT(79.005 20.92)",
            contact_email="sup1@example.com",
            is_discoverable=True,
        )
        sup2 = Organization(
            id=uuid4(),
            name="Factory Beta Hingna",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="Hingna",
            city="Nagpur",
            state="MH",
            country="India",
            latitude=21.119,
            longitude=78.995,
            location="POINT(78.995 21.119)",
            contact_email="sup2@example.com",
            is_discoverable=True,
        )
        sup_unverified = Organization(
            id=uuid4(),
            name="Pending Supplier",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.PENDING,
            address="Pending",
            city="Nagpur",
            state="MH",
            country="India",
            latitude=21.1,
            longitude=79.0,
            location="POINT(79.0 21.1)",
            contact_email="pend@example.com",
            is_discoverable=True,
        )
        outsider = Organization(
            id=uuid4(),
            name="Third Party Unrelated",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="Pune",
            city="Pune",
            state="MH",
            country="India",
            latitude=18.5,
            longitude=73.8,
            location="POINT(73.8 18.5)",
            contact_email="out@example.com",
            is_discoverable=True,
        )
        buyer_user = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="Buyer", role=UserRole.ORG_ADMIN)
        sup1_user = User(id=uuid4(), organization_id=sup1.id, email="s1@a.com", password_hash="x", full_name="Sup1", role=UserRole.ORG_ADMIN)
        sup2_user = User(id=uuid4(), organization_id=sup2.id, email="s2@a.com", password_hash="x", full_name="Sup2", role=UserRole.ORG_USER)
        out_user = User(id=uuid4(), organization_id=outsider.id, email="o@a.com", password_hash="x", full_name="Out", role=UserRole.ORG_USER)

        part = Part(
            id=uuid4(),
            canonical_part_number="6205-2RS",
            name="Deep Groove Ball Bearing 6205-2RS",
            category="Bearings",
            manufacturer="SKF",
        )
        db.add_all([buyer, sup1, sup2, sup_unverified, outsider, buyer_user, sup1_user, sup2_user, out_user, part])
        db.flush()

        inv1 = Inventory(
            id=uuid4(),
            organization_id=sup1.id,
            part_id=part.id,
            original_name="SKF 6205-2RS",
            available_quantity=8,
            reserved_quantity=0,
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add(inv1)
        db.commit()

        data = {
            "session_local": SessionLocal,
            "buyer_id": str(buyer.id),
            "sup1_id": str(sup1.id),
            "sup2_id": str(sup2.id),
            "sup_unverified_id": str(sup_unverified.id),
            "part_id": str(part.id),
            "inv1_id": str(inv1.id),
            "buyer_token": create_access_token(buyer_user.id, buyer.id, UserRole.ORG_ADMIN.value),
            "sup1_token": create_access_token(sup1_user.id, sup1.id, UserRole.ORG_ADMIN.value),
            "sup2_token": create_access_token(sup2_user.id, sup2.id, UserRole.ORG_USER.value),
            "out_token": create_access_token(out_user.id, outsider.id, UserRole.ORG_USER.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_rfq_draft_send_idempotency_and_no_stock_deduction(rfq_env: dict[str, object]) -> None:
    client = cast(TestClient, rfq_env["client"])
    buyer_token = cast(str, rfq_env["buyer_token"])
    sup1_token = cast(str, rfq_env["sup1_token"])
    sup2_token = cast(str, rfq_env["sup2_token"])
    out_token = cast(str, rfq_env["out_token"])

    payload = {
        "part_id": rfq_env["part_id"],
        "required_quantity": 4,
        "unit": "pcs",
        "urgency": RequestUrgency.HIGH.value,
        "technical_notes": "Must be sealed 2RS bearing",
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
        "targets": [
            {"supplier_organization_id": rfq_env["sup1_id"], "source_inventory_id": rfq_env["inv1_id"]},
            {"supplier_organization_id": rfq_env["sup2_id"]},
        ],
        "send_immediately": False,
        "idempotency_key": "idem-rfq-001",
    }

    r1 = client.post("/api/v1/rfqs", headers={"Authorization": f"Bearer {buyer_token}"}, json=payload)
    assert r1.status_code == 201, r1.text
    rfq = r1.json()
    assert rfq["status"] == "DRAFT"
    assert len(rfq["targets"]) == 2
    rfq_id = rfq["id"]

    # Idempotent retry returns the exact same RFQ without duplicating
    r_dup = client.post("/api/v1/rfqs", headers={"Authorization": f"Bearer {buyer_token}"}, json=payload)
    assert r_dup.status_code == 201
    assert r_dup.json()["id"] == rfq_id

    # Targeted supplier cannot see DRAFT RFQ yet
    assert client.get(f"/api/v1/rfqs/{rfq_id}", headers={"Authorization": f"Bearer {sup1_token}"}).status_code == 403

    # Targeted supplier cannot send RFQ
    assert client.post(f"/api/v1/rfqs/{rfq_id}/send", headers={"Authorization": f"Bearer {sup1_token}"}).status_code == 403

    # Buyer sends RFQ
    r_send = client.post(f"/api/v1/rfqs/{rfq_id}/send", headers={"Authorization": f"Bearer {buyer_token}"})
    assert r_send.status_code == 200
    assert r_send.json()["status"] == "SENT"
    assert len(r_send.json()["events"]) == 2

    # Targeted supplier sees ONLY its own target row (protects competing suppliers)
    r_sup1 = client.get(f"/api/v1/rfqs/{rfq_id}", headers={"Authorization": f"Bearer {sup1_token}"})
    assert r_sup1.status_code == 200
    assert len(r_sup1.json()["targets"]) == 1
    assert r_sup1.json()["targets"][0]["supplier_organization_id"] == rfq_env["sup1_id"]

    # Third party gets 403
    assert client.get(f"/api/v1/rfqs/{rfq_id}", headers={"Authorization": f"Bearer {out_token}"}).status_code == 403

    # Sup2 declines RFQ
    r_dec = client.post(
        f"/api/v1/rfqs/{rfq_id}/decline",
        headers={"Authorization": f"Bearer {sup2_token}"},
        json={"reason": "Out of stock locally"},
    )
    assert r_dec.status_code == 200
    assert r_dec.json()["targets"][0]["target_status"] == "DECLINED"

    # Inventory remains completely untouched
    from uuid import UUID as _U
    SessionLocal = rfq_env["session_local"]
    with SessionLocal() as db:  # type: ignore[operator]
        inv_obj = db.get(Inventory, _U(cast(str, rfq_env["inv1_id"])))
        assert inv_obj is not None
        assert inv_obj.available_quantity == 8
        assert inv_obj.reserved_quantity == 0


def test_rfq_rejects_self_or_unverified_supplier_and_tracks_cancel_close(rfq_env: dict[str, object]) -> None:
    client = cast(TestClient, rfq_env["client"])
    buyer_token = cast(str, rfq_env["buyer_token"])

    r_self = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "requested_part_name": "Bearing 6205",
            "required_quantity": 2,
            "targets": [{"supplier_organization_id": rfq_env["buyer_id"]}],
        },
    )
    assert r_self.status_code == 422

    r_unv = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "requested_part_name": "Bearing 6205",
            "required_quantity": 2,
            "targets": [{"supplier_organization_id": rfq_env["sup_unverified_id"]}],
        },
    )
    assert r_unv.status_code == 422

    r_sent = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "requested_part_name": "Bearing 6205-2RS",
            "required_quantity": 4,
            "targets": [{"supplier_organization_id": rfq_env["sup1_id"]}],
            "send_immediately": True,
        },
    )
    assert r_sent.status_code == 201
    rfq_id = r_sent.json()["id"]

    r_close = client.post(
        f"/api/v1/rfqs/{rfq_id}/close",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"reason": "Sourced elsewhere"},
    )
    assert r_close.status_code == 200
    assert r_close.json()["status"] == "CLOSED"

    # Cannot cancel after CLOSED
    assert client.post(f"/api/v1/rfqs/{rfq_id}/cancel", headers={"Authorization": f"Bearer {buyer_token}"}).status_code == 409
