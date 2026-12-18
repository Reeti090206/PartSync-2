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
def quote_env() -> Generator[dict[str, object], None, None]:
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
        sup2 = Organization(
            id=uuid4(), name="Hingna Sup", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="Hingna", city="Nagpur", state="MH", country="India",
            latitude=21.119, longitude=78.995, location="POINT(78.995 21.119)",
            contact_email="s2@example.com", is_discoverable=True,
        )
        sup3 = Organization(
            id=uuid4(), name="Untargeted Sup", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Pune", city="Pune", state="MH", country="India",
            latitude=18.52, longitude=73.85, location="POINT(73.85 18.52)",
            contact_email="s3@example.com", is_discoverable=True,
        )
        b_user = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s1_user = User(id=uuid4(), organization_id=sup1.id, email="s1@a.com", password_hash="x", full_name="S1", role=UserRole.ORG_ADMIN)
        s2_user = User(id=uuid4(), organization_id=sup2.id, email="s2@a.com", password_hash="x", full_name="S2", role=UserRole.ORG_ADMIN)
        s3_user = User(id=uuid4(), organization_id=sup3.id, email="s3@a.com", password_hash="x", full_name="S3", role=UserRole.ORG_ADMIN)

        p_2rs = Part(
            id=uuid4(), canonical_part_number="6205-2RS", name="Bearing 6205-2RS",
            category="Bearings", manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "2RS"},
        )
        p_zz = Part(
            id=uuid4(), canonical_part_number="6205-ZZ", name="Bearing 6205-ZZ",
            category="Bearings", manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "ZZ"},
        )
        db.add_all([buyer, sup1, sup2, sup3, b_user, s1_user, s2_user, s3_user, p_2rs, p_zz])
        db.flush()

        inv1 = Inventory(
            id=uuid4(), organization_id=sup1.id, part_id=p_2rs.id,
            original_name="SKF 6205-2RS", available_quantity=8, reserved_quantity=0,
            condition=PartCondition.NEW, verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add(inv1)
        db.commit()

        env_data = {
            "session_local": SessionLocal,
            "sup1_id": str(sup1.id),
            "sup2_id": str(sup2.id),
            "part_2rs_id": str(p_2rs.id),
            "part_zz_id": str(p_zz.id),
            "inv1_id": str(inv1.id),
            "buyer_token": create_access_token(b_user.id, buyer.id, UserRole.ORG_ADMIN.value),
            "sup1_token": create_access_token(s1_user.id, sup1.id, UserRole.ORG_ADMIN.value),
            "sup2_token": create_access_token(s2_user.id, sup2.id, UserRole.ORG_ADMIN.value),
            "sup3_token": create_access_token(s3_user.id, sup3.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **env_data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_quotation_submit_version_history_isolation_and_withdraw(quote_env: dict[str, object]) -> None:
    client = cast(TestClient, quote_env["client"])
    buyer_token = cast(str, quote_env["buyer_token"])
    sup1_token = cast(str, quote_env["sup1_token"])
    sup2_token = cast(str, quote_env["sup2_token"])
    sup3_token = cast(str, quote_env["sup3_token"])

    rfq_resp = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "part_id": quote_env["part_2rs_id"],
            "required_quantity": 4,
            "targets": [
                {"supplier_organization_id": quote_env["sup1_id"], "source_inventory_id": quote_env["inv1_id"]},
                {"supplier_organization_id": quote_env["sup2_id"]},
            ],
            "send_immediately": True,
        },
    )
    assert rfq_resp.status_code == 201
    rfq_id = rfq_resp.json()["id"]

    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()

    # Untargeted supplier and buyer cannot quote
    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup3_token}"},
        json={"unit_price": "350.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 2, "valid_until": future},
    ).status_code == 403
    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"unit_price": "350.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 2, "valid_until": future},
    ).status_code == 403

    # Sup1 submits v1 exact quotation
    q1 = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={
            "source_inventory_id": quote_env["inv1_id"],
            "unit_price": "410.00",
            "currency": "INR",
            "offered_quantity": 4,
            "lead_time_days": 2,
            "warranty_terms": "6 months OEM",
            "valid_until": future,
        },
    )
    assert q1.status_code == 201, q1.text
    q1_data = q1.json()
    assert q1_data["current_version"] == 1
    assert Decimal(str(q1_data["total_price"])) == Decimal("1640.00")
    assert q1_data["compatibility_classification"] == "EXACT"
    q1_id = q1_data["id"]

    # Sup1 revises via PUT -> creates immutable v2 while preserving v1
    q1_rev = client.put(
        f"/api/v1/quotations/{q1_id}",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={
            "source_inventory_id": quote_env["inv1_id"],
            "unit_price": "385.00",
            "currency": "INR",
            "offered_quantity": 4,
            "lead_time_days": 1,
            "warranty_terms": "12 months OEM",
            "valid_until": future,
        },
    )
    assert q1_rev.status_code == 200
    rev_data = q1_rev.json()
    assert rev_data["current_version"] == 2
    assert len(rev_data["versions"]) == 2
    assert Decimal(str(rev_data["versions"][0]["unit_price"])) == Decimal("410.00")
    assert Decimal(str(rev_data["versions"][1]["unit_price"])) == Decimal("385.00")

    # Sup2 submits quote for alternative 6205-ZZ -> Phase 4 evaluates compatibility (NOT EXACT)
    q2 = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup2_token}"},
        json={
            "part_id": quote_env["part_zz_id"],
            "unit_price": "340.00",
            "currency": "INR",
            "offered_quantity": 4,
            "lead_time_days": 1,
            "valid_until": future,
        },
    )
    assert q2.status_code == 201
    assert q2.json()["compatibility_classification"] != "EXACT"

    # Buyer sees all 2 quotations; Sup1 sees ONLY Sup1's quotation; Sup2 gets 403 on Sup1 quote ID
    assert len(client.get(f"/api/v1/rfqs/{rfq_id}/quotations", headers={"Authorization": f"Bearer {buyer_token}"}).json()) == 2
    sup1_list = client.get(f"/api/v1/rfqs/{rfq_id}/quotations", headers={"Authorization": f"Bearer {sup1_token}"}).json()
    assert len(sup1_list) == 1
    assert sup1_list[0]["id"] == q1_id
    assert client.get(f"/api/v1/quotations/{q1_id}", headers={"Authorization": f"Bearer {sup2_token}"}).status_code == 403

    # Sup2 withdraws its quotation -> status WITHDRAWN -> further revision blocked (409)
    q2_id = q2.json()["id"]
    w = client.post(f"/api/v1/quotations/{q2_id}/withdraw", headers={"Authorization": f"Bearer {sup2_token}"})
    assert w.status_code == 200
    assert w.json()["status"] == "WITHDRAWN"
    assert client.put(
        f"/api/v1/quotations/{q2_id}",
        headers={"Authorization": f"Bearer {sup2_token}"},
        json={"unit_price": "300.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 1, "valid_until": future},
    ).status_code == 409

    # Inventory remains completely untouched
    SessionLocal = quote_env["session_local"]
    with SessionLocal() as db:  # type: ignore[operator]
        inv_obj = db.get(Inventory, UUID(cast(str, quote_env["inv1_id"])))
        assert inv_obj is not None
        assert inv_obj.available_quantity == 8
        assert inv_obj.reserved_quantity == 0


def test_cannot_quote_closed_or_draft_rfq_or_past_validity(quote_env: dict[str, object]) -> None:
    client = cast(TestClient, quote_env["client"])
    buyer_token = cast(str, quote_env["buyer_token"])
    sup1_token = cast(str, quote_env["sup1_token"])

    r_draft = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"requested_part_name": "6205-2RS", "required_quantity": 2, "targets": [{"supplier_organization_id": quote_env["sup1_id"]}], "send_immediately": False},
    )
    rfq_id = r_draft.json()["id"]
    future = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()

    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "100.00", "currency": "INR", "offered_quantity": 2, "lead_time_days": 1, "valid_until": future},
    ).status_code == 409

    assert client.post(f"/api/v1/rfqs/{rfq_id}/send", headers={"Authorization": f"Bearer {buyer_token}"}).status_code == 200
    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "100.00", "currency": "INR", "offered_quantity": 2, "lead_time_days": 1, "valid_until": past},
    ).status_code == 422

    assert client.post(f"/api/v1/rfqs/{rfq_id}/close", headers={"Authorization": f"Bearer {buyer_token}"}).status_code == 200
    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "100.00", "currency": "INR", "offered_quantity": 2, "lead_time_days": 1, "valid_until": future},
    ).status_code == 409
