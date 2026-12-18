from collections.abc import Generator
from datetime import datetime, timedelta, timezone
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
def cmp_env() -> Generator[dict[str, object], None, None]:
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
            id=uuid4(), name="INR Exact Supplier", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori", city="Nagpur", state="MH", country="India",
            latitude=20.92, longitude=79.005, location="POINT(79.005 20.92)",
            contact_email="s1@example.com", is_discoverable=True,
        )
        sup2 = Organization(
            id=uuid4(), name="USD Fast Supplier", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Hingna", city="Nagpur", state="MH", country="India",
            latitude=21.119, longitude=78.995, location="POINT(78.995 21.119)",
            contact_email="s2@example.com", is_discoverable=True,
        )
        sup3 = Organization(
            id=uuid4(), name="Cheap Incompatible Supplier", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Nagpur", city="Nagpur", state="MH", country="India",
            latitude=21.10, longitude=79.01, location="POINT(79.01 21.10)",
            contact_email="s3@example.com", is_discoverable=True,
        )
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s1_u = User(id=uuid4(), organization_id=sup1.id, email="s1@a.com", password_hash="x", full_name="S1", role=UserRole.ORG_ADMIN)
        s2_u = User(id=uuid4(), organization_id=sup2.id, email="s2@a.com", password_hash="x", full_name="S2", role=UserRole.ORG_ADMIN)
        s3_u = User(id=uuid4(), organization_id=sup3.id, email="s3@a.com", password_hash="x", full_name="S3", role=UserRole.ORG_ADMIN)

        p_exact = Part(
            id=uuid4(), canonical_part_number="6205-2RS", name="Bearing 6205-2RS",
            category="Bearings", manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "2RS"},
        )
        p_incompat = Part(
            id=uuid4(), canonical_part_number="6308-2RS", name="Bearing 6308-2RS",
            category="Bearings", manufacturer="SKF",
            specs={"bore_diameter_mm": 40, "outer_diameter_mm": 90, "width_mm": 23, "seal_type": "2RS"},
        )
        db.add_all([buyer, sup1, sup2, sup3, b_u, s1_u, s2_u, s3_u, p_exact, p_incompat])
        db.commit()

        env_data = {
            "session_local": SessionLocal,
            "sup1_id": str(sup1.id),
            "sup2_id": str(sup2.id),
            "sup3_id": str(sup3.id),
            "p_exact_id": str(p_exact.id),
            "p_incompat_id": str(p_incompat.id),
            "buyer_token": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "sup1_token": create_access_token(s1_u.id, sup1.id, UserRole.ORG_ADMIN.value),
            "sup2_token": create_access_token(s2_u.id, sup2.id, UserRole.ORG_ADMIN.value),
            "sup3_token": create_access_token(s3_u.id, sup3.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **env_data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_quote_comparison_currency_safety_incompatible_guard_and_selection(cmp_env: dict[str, object]) -> None:
    client = cast(TestClient, cmp_env["client"])
    buyer_token = cast(str, cmp_env["buyer_token"])
    sup1_token = cast(str, cmp_env["sup1_token"])
    sup2_token = cast(str, cmp_env["sup2_token"])
    sup3_token = cast(str, cmp_env["sup3_token"])

    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "part_id": cmp_env["p_exact_id"],
            "required_quantity": 4,
            "targets": [
                {"supplier_organization_id": cmp_env["sup1_id"]},
                {"supplier_organization_id": cmp_env["sup2_id"]},
                {"supplier_organization_id": cmp_env["sup3_id"]},
            ],
            "send_immediately": True,
        },
    ).json()["id"]

    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    q1 = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "400.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 3, "valid_until": future},
    ).json()
    q2 = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup2_token}"},
        json={"unit_price": "5.50", "currency": "USD", "offered_quantity": 4, "lead_time_days": 1, "valid_until": future},
    ).json()
    q3 = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup3_token}"},
        json={
            "part_id": cmp_env["p_incompat_id"],
            "unit_price": "50.00",
            "currency": "INR",
            "offered_quantity": 10,
            "lead_time_days": 1,
            "valid_until": future,
        },
    ).json()
    assert q3["compatibility_classification"] == "INCOMPATIBLE"

    # Suppliers cannot access comparison or selection
    assert client.get(f"/api/v1/rfqs/{rfq_id}/compare", headers={"Authorization": f"Bearer {sup1_token}"}).status_code == 403
    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"quotation_id": q1["id"]},
    ).status_code == 403

    # Comparison detects mixed currencies cleanly and blocks incompatible quote from recommendation
    cmp_resp = client.get(f"/api/v1/rfqs/{rfq_id}/compare", headers={"Authorization": f"Bearer {buyer_token}"})
    assert cmp_resp.status_code == 200, cmp_resp.text
    cmp_data = cmp_resp.json()
    assert cmp_data["currency_mismatch"] is True
    assert set(cmp_data["currencies_present"]) == {"INR", "USD"}
    assert cmp_data["lowest_unit_price_by_currency"]["INR"] == q1["id"]
    assert cmp_data["lowest_unit_price_by_currency"]["USD"] == q2["id"]
    assert cmp_data["recommended_quotation_id"] != q3["id"]
    incompat_item = next(i for i in cmp_data["items"] if i["quotation"]["id"] == q3["id"])
    assert incompat_item["is_incompatible"] is True
    assert incompat_item["is_eligible_for_selection"] is False

    # Selecting INCOMPATIBLE quotation is rejected with 422
    r_incompat = client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q3["id"]},
    )
    assert r_incompat.status_code == 422

    # Select winning quotation q1 -> q2 and q3 automatically rejected; RFQ closed
    r_win = client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q1["id"], "selection_note": "Local INR invoice preferred"},
    )
    assert r_win.status_code == 200, r_win.text
    win_data = r_win.json()
    assert win_data["rfq"]["selected_quotation_id"] == q1["id"]
    assert win_data["rfq"]["status"] == "CLOSED"
    assert win_data["selected_quotation"]["status"] == "ACCEPTED"
    assert set(win_data["rejected_quotation_ids"]) == {q2["id"], q3["id"]}

    # Conflicting second selection is blocked with 409
    assert client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q2["id"]},
    ).status_code == 409


def test_cannot_select_expired_quotation(cmp_env: dict[str, object]) -> None:
    client = cast(TestClient, cmp_env["client"])
    buyer_token = cast(str, cmp_env["buyer_token"])
    sup1_token = cast(str, cmp_env["sup1_token"])

    rfq_id = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={
            "part_id": cmp_env["p_exact_id"],
            "required_quantity": 2,
            "targets": [{"supplier_organization_id": cmp_env["sup1_id"]}],
            "send_immediately": True,
        },
    ).json()["id"]

    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    q1_id = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {sup1_token}"},
        json={"unit_price": "400.00", "currency": "INR", "offered_quantity": 2, "lead_time_days": 1, "valid_until": future},
    ).json()["id"]

    # Force valid_until into the past to simulate expiry
    SessionLocal = cmp_env["session_local"]
    with SessionLocal() as db:  # type: ignore[operator]
        q_row = db.get(Quotation, UUID(q1_id))
        assert q_row is not None
        q_row.valid_until = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()

    r_sel = client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {buyer_token}"},
        json={"quotation_id": q1_id},
    )
    assert r_sel.status_code == 409
