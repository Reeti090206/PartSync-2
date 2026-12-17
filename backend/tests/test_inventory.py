from collections.abc import Generator
from datetime import datetime, timezone
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.models import Base
from app.db.session import get_db
from app.main import app
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part
from app.modules.organizations.models import Organization, VerificationLog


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
def inv_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _register_geo_funcs(dbapi_conn: object, _conn_record: object) -> None:
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)  # type: ignore[attr-defined]
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)  # type: ignore[attr-defined]
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)  # type: ignore[attr-defined]

    for model in (Organization, User, Part, Inventory):
        @event.listens_for(model, "before_insert")
        def _set_ts(_mapper: object, _conn: object, target: object) -> None:
            now = datetime.now(timezone.utc)
            if hasattr(target, "created_at") and getattr(target, "created_at") is None:
                setattr(target, "created_at", now)
            if hasattr(target, "updated_at") and getattr(target, "updated_at") is None:
                setattr(target, "updated_at", now)

    @event.listens_for(Inventory, "before_update")
    def _update_inv_ts(_mapper: object, _conn: object, target: Inventory) -> None:
        target.updated_at = datetime.now(timezone.utc)

    @event.listens_for(VerificationLog, "before_insert")
    def _set_log_ts(_mapper: object, _conn: object, target: VerificationLog) -> None:
        target.created_at = target.created_at or datetime.now(timezone.utc)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine, checkfirst=True)

    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    verified_org_id, pending_org_id, other_org_id = uuid4(), uuid4(), uuid4()
    owner_id, pending_user_id, other_user_id = uuid4(), uuid4(), uuid4()
    part_1_id, part_2_id = uuid4(), uuid4()

    with TestingSessionLocal() as db:
        db.add_all(
            [
                Organization(
                    id=verified_org_id, name="Factory Beta", org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED, address="Hingna MIDC",
                    city="Nagpur", state="MH", latitude=21.11, longitude=78.99,
                    location="POINT(78.99 21.11)", contact_email="beta@example.com", is_synthetic=True,
                ),
                Organization(
                    id=pending_org_id, name="Pending Shop", org_type=OrgType.REPAIR_SHOP,
                    verification_status=VerificationStatus.PENDING, address="Sitabuldi",
                    city="Nagpur", state="MH", latitude=21.14, longitude=79.08,
                    location="POINT(79.08 21.14)", contact_email="pending@example.com", is_synthetic=True,
                ),
                Organization(
                    id=other_org_id, name="Factory Alpha", org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED, address="MIHAN",
                    city="Nagpur", state="MH", latitude=21.05, longitude=79.04,
                    location="POINT(79.04 21.05)", contact_email="alpha@example.com", is_synthetic=True,
                ),
            ]
        )
        db.add_all(
            [
                User(id=owner_id, organization_id=verified_org_id, email="owner@beta.example", password_hash="h", full_name="Beta Owner", role=UserRole.ORG_ADMIN),
                User(id=pending_user_id, organization_id=pending_org_id, email="owner@pending.example", password_hash="h", full_name="Pending Owner", role=UserRole.ORG_ADMIN),
                User(id=other_user_id, organization_id=other_org_id, email="owner@alpha.example", password_hash="h", full_name="Alpha Owner", role=UserRole.ORG_ADMIN),
            ]
        )
        db.add_all(
            [
                Part(id=part_1_id, canonical_part_number="6205-2RS", name="Bearing 6205-2RS", category="Bearings", specs="{}", is_synthetic=True),
                Part(id=part_2_id, canonical_part_number="6205-ZZ", name="Bearing 6205-ZZ", category="Bearings", specs="{}", is_synthetic=True),
            ]
        )
        db.commit()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield {
            "client": client,
            "SessionMaker": TestingSessionLocal,
            "verified_org_id": verified_org_id,
            "part_1_id": part_1_id,
            "part_2_id": part_2_id,
            "owner_token": create_access_token(owner_id, verified_org_id, UserRole.ORG_ADMIN.value),
            "pending_token": create_access_token(pending_user_id, pending_org_id, UserRole.ORG_ADMIN.value),
            "other_token": create_access_token(other_user_id, other_org_id, UserRole.ORG_ADMIN.value),
        }
    app.dependency_overrides.clear()


def test_create_inventory_and_validation_rules(inv_env: dict[str, object]) -> None:
    client = cast(TestClient, inv_env["client"])
    headers = {"Authorization": f"Bearer {inv_env['owner_token']}"}
    pending_headers = {"Authorization": f"Bearer {inv_env['pending_token']}"}
    part_1_id = str(inv_env["part_1_id"])

    # Unverified org cannot create inventory
    unverified_res = client.post(
        "/api/v1/inventory",
        json={"part_id": part_1_id, "original_name": "Bearing 6205", "available_quantity": 5},
        headers=pending_headers,
    )
    assert unverified_res.status_code == 403
    assert unverified_res.json()["error"]["code"] == "ORG_NOT_VERIFIED"

    # Negative available_quantity -> 422
    assert (
        client.post(
            "/api/v1/inventory",
            json={"part_id": part_1_id, "original_name": "Bearing", "available_quantity": -1},
            headers=headers,
        ).status_code
        == 422
    )

    # reserved_quantity > available_quantity -> 422
    assert (
        client.post(
            "/api/v1/inventory",
            json={
                "part_id": part_1_id,
                "original_name": "Bearing",
                "available_quantity": 3,
                "reserved_quantity": 5,
            },
            headers=headers,
        ).status_code
        == 422
    )

    # Negative unit_price -> 422
    assert (
        client.post(
            "/api/v1/inventory",
            json={
                "part_id": part_1_id,
                "original_name": "Bearing",
                "available_quantity": 3,
                "unit_price": -10.5,
            },
            headers=headers,
        ).status_code
        == 422
    )

    # Missing canonical part -> 404
    assert (
        client.post(
            "/api/v1/inventory",
            json={"part_id": str(uuid4()), "original_name": "Bearing", "available_quantity": 3},
            headers=headers,
        ).status_code
        == 404
    )

    # Valid creation
    create_res = client.post(
        "/api/v1/inventory",
        json={
            "part_id": part_1_id,
            "original_part_number": "SKF 6205 2RS1",
            "original_name": "Ball Bearing 25x52x15 Rubber Sealed",
            "condition": "NEW",
            "available_quantity": 3,
            "reserved_quantity": 0,
            "unit_price": 420.00,
            "currency": "inr",
            "warehouse_location": "Rack B-04",
            "is_synthetic": True,
        },
        headers=headers,
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()
    assert created["original_name"] == "Ball Bearing 25x52x15 Rubber Sealed"
    assert created["currency"] == "INR"
    assert created["free_quantity"] == 3

    # Duplicate (org, part, condition) -> 409
    dup_res = client.post(
        "/api/v1/inventory",
        json={
            "part_id": part_1_id,
            "original_name": "Duplicate listing",
            "condition": "NEW",
            "available_quantity": 2,
        },
        headers=headers,
    )
    assert dup_res.status_code == 409
    assert dup_res.json()["error"]["code"] == "INVENTORY_DUPLICATE"


def test_list_filter_paginate_update_verify_and_delete(inv_env: dict[str, object]) -> None:
    client = cast(TestClient, inv_env["client"])
    SessionMaker = cast(sessionmaker[Session], inv_env["SessionMaker"])
    headers = {"Authorization": f"Bearer {inv_env['owner_token']}"}
    other_headers = {"Authorization": f"Bearer {inv_env['other_token']}"}
    part_1_id = str(inv_env["part_1_id"])
    part_2_id = str(inv_env["part_2_id"])

    r1 = client.post(
        "/api/v1/inventory",
        json={
            "part_id": part_1_id,
            "original_name": "Rubber Seal 6205-2RS",
            "condition": "NEW",
            "available_quantity": 5,
            "reserved_quantity": 2,
            "unit_price": 420.00,
        },
        headers=headers,
    )
    r2 = client.post(
        "/api/v1/inventory",
        json={
            "part_id": part_2_id,
            "original_name": "Metal Shield 6205-ZZ",
            "condition": "SURPLUS_UNUSED",
            "available_quantity": 0,
            "unit_price": 350.00,
        },
        headers=headers,
    )
    assert r1.status_code == 201 and r2.status_code == 201
    inv1_id = r1.json()["id"]
    inv2_id = r2.json()["id"]

    # Filter by in_stock_only & query & pagination
    in_stock = client.get("/api/v1/inventory?in_stock_only=true&q=Rubber", headers=headers)
    assert in_stock.status_code == 200
    assert in_stock.json()["total"] == 1
    assert in_stock.json()["items"][0]["id"] == inv1_id

    page_1 = client.get("/api/v1/inventory?page=1&page_size=1", headers=headers)
    assert page_1.status_code == 200
    assert page_1.json()["total"] == 2
    assert len(page_1.json()["items"]) == 1

    # Cross-org read blocked
    assert client.get(f"/api/v1/inventory/{inv1_id}", headers=other_headers).status_code == 403

    # Update preserves original_name and rejects available < reserved
    bad_upd = client.patch(f"/api/v1/inventory/{inv1_id}", json={"available_quantity": 1}, headers=headers)
    assert bad_upd.status_code == 400
    assert bad_upd.json()["error"]["code"] == "INVALID_QUANTITY"

    upd = client.patch(
        f"/api/v1/inventory/{inv1_id}",
        json={"available_quantity": 6, "unit_price": 430.00, "refresh_verification": True},
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.json()["available_quantity"] == 6
    assert upd.json()["free_quantity"] == 4
    assert upd.json()["original_name"] == "Rubber Seal 6205-2RS"

    # Verify inventory endpoint updates last_verified_at and writes VerificationLog
    verify_res = client.post(
        f"/api/v1/inventory/{inv1_id}/verify",
        json={"verification_status": "VERIFIED", "available_quantity": 7, "reason": "Physical bin count"},
        headers=headers,
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["available_quantity"] == 7
    assert verify_res.json()["verification_status"] == "VERIFIED"

    with SessionMaker() as db:
        logs = db.execute(select(VerificationLog)).scalars().all()
        assert len(logs) == 1
        assert f"[INVENTORY:{inv1_id}]" in (logs[0].reason or "")

    # Cannot delete reserved stock
    del_reserved = client.delete(f"/api/v1/inventory/{inv1_id}", headers=headers)
    assert del_reserved.status_code == 409
    assert del_reserved.json()["error"]["code"] == "ACTIVE_RESERVATIONS_EXIST"

    # Can delete unreserved stock
    assert client.delete(f"/api/v1/inventory/{inv2_id}", headers=headers).status_code == 204
