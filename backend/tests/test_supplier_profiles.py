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
def supplier_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)

    for model in (Organization, User, Part, Inventory):
        @event.listens_for(model, "before_insert")
        def _set_ts(_mapper: object, _conn: object, target: object) -> None:
            now = datetime.now(timezone.utc)
            if hasattr(target, "created_at") and getattr(target, "created_at") is None:
                setattr(target, "created_at", now)
            if hasattr(target, "updated_at") and getattr(target, "updated_at") is None:
                setattr(target, "updated_at", now)
            if hasattr(target, "last_verified_at") and getattr(target, "last_verified_at") is None:
                setattr(target, "last_verified_at", now)

        @event.listens_for(model, "before_update")
        def _set_upd(_mapper: object, _conn: object, target: object) -> None:
            if hasattr(target, "updated_at"):
                setattr(target, "updated_at", datetime.now(timezone.utc))

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestingSessionLocal() as db:
        supplier_verified = Organization(
            id=uuid4(),
            name="Precision Bearings Nagpur",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED,
            address="Plot 12 Private Industrial Road",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.100,
            longitude=79.020,
            location="POINT(79.020 21.100)",
            contact_email="secret-owner@precision-nagpur.example",
            contact_phone="+91-9999900001",
            is_discoverable=True,
            public_description="Verified bearing distributor in Hingna & Butibori",
            supplier_categories=["Bearings", "Seals"],
            supported_manufacturers=["SKF"],
            hide_exact_coordinates=False,
            show_public_contact=True,
            public_contact_email="sales@precision-nagpur.example",
            public_contact_phone="+91-712-2223344",
        )
        supplier_hidden_coords = Organization(
            id=uuid4(),
            name="Discrete Repairs Pune",
            org_type=OrgType.REPAIR_SHOP,
            verification_status=VerificationStatus.VERIFIED,
            address="Secret Basement Unit 4",
            city="Pune",
            state="Maharashtra",
            country="India",
            latitude=18.5204,
            longitude=73.8567,
            location="POINT(73.8567 18.5204)",
            contact_email="hidden@discrete.example",
            contact_phone="+91-9999900002",
            is_discoverable=True,
            public_description="Refurbished industrial motors",
            supplier_categories=["Motors"],
            supported_manufacturers=["Siemens"],
            hide_exact_coordinates=True,
            show_public_contact=False,
        )
        supplier_pending = Organization(
            id=uuid4(),
            name="Unverified Parts Co",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.PENDING,
            address="Unknown Street",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.11,
            longitude=79.05,
            location="POINT(79.05 21.11)",
            contact_email="pending@parts.example",
            is_discoverable=True,
        )
        supplier_private = Organization(
            id=uuid4(),
            name="Private Stock Warehouse",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="Private Gate 7",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.12,
            longitude=79.06,
            location="POINT(79.06 21.12)",
            contact_email="private@factory.example",
            is_discoverable=False,
        )
        admin_org = Organization(
            id=uuid4(),
            name="PartSync Network Admin",
            org_type=OrgType.ADMIN,
            verification_status=VerificationStatus.VERIFIED,
            address="HQ",
            city="Bengaluru",
            state="Karnataka",
            country="India",
            latitude=12.97,
            longitude=77.59,
            location="POINT(77.59 12.97)",
            contact_email="admin@partsync.example",
            is_discoverable=True,
        )
        db.add_all([supplier_verified, supplier_hidden_coords, supplier_pending, supplier_private, admin_org])

        owner_user = User(
            id=uuid4(),
            organization_id=supplier_verified.id,
            email="owner@precision-nagpur.example",
            password_hash="hashed",
            full_name="Owner One",
            role=UserRole.ORG_ADMIN,
        )
        member_user = User(
            id=uuid4(),
            organization_id=supplier_verified.id,
            email="staff@precision-nagpur.example",
            password_hash="hashed",
            full_name="Staff One",
            role=UserRole.ORG_USER,
        )
        db.add_all([owner_user, member_user])

        part_fag = Part(
            id=uuid4(),
            canonical_part_number="6205-2RS",
            name="Deep Groove Ball Bearing 6205-2RS",
            category="Bearings",
            manufacturer="FAG",
        )
        db.add(part_fag)
        db.flush()

        inv_verified = Inventory(
            id=uuid4(),
            organization_id=supplier_verified.id,
            part_id=part_fag.id,
            original_part_number="6205-2RS",
            original_name="FAG 6205-2RS Bearing",
            available_quantity=10,
            reserved_quantity=2,
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        inv_unverified = Inventory(
            id=uuid4(),
            organization_id=supplier_verified.id,
            part_id=part_fag.id,
            original_part_number="6205-2RS",
            original_name="FAG 6205-2RS Bearing Pending",
            available_quantity=99,
            reserved_quantity=0,
            condition=PartCondition.REFURBISHED,
            verification_status=InventoryVerificationStatus.PENDING,
        )
        db.add_all([inv_verified, inv_unverified])
        db.commit()

        ids = {
            "supplier_verified_id": supplier_verified.id,
            "supplier_hidden_id": supplier_hidden_coords.id,
            "supplier_pending_id": supplier_pending.id,
            "supplier_private_id": supplier_private.id,
            "admin_org_id": admin_org.id,
            "owner_token": create_access_token(
                owner_user.id,
                supplier_verified.id,
                UserRole.ORG_ADMIN.value,
            ),
            "member_token": create_access_token(
                member_user.id,
                supplier_verified.id,
                UserRole.ORG_USER.value,
            ),
        }

    with TestClient(app) as client:
        yield {"client": client, **ids}

    app.dependency_overrides.clear()
    engine.dispose()


def test_public_discovery_returns_only_verified_discoverable_suppliers(supplier_env: dict[str, object]) -> None:
    client = cast(TestClient, supplier_env["client"])
    resp = client.get("/api/v1/suppliers")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    names = {item["name"] for item in data["items"]}
    assert names == {"Precision Bearings Nagpur", "Discrete Repairs Pune"}

    precision = next(item for item in data["items"] if item["name"] == "Precision Bearings Nagpur")
    assert "address" not in precision
    assert "contact_email" not in precision
    assert "contact_phone" not in precision
    assert precision["public_contact_email"] == "sales@precision-nagpur.example"
    assert precision["latitude"] == pytest.approx(21.100)
    assert precision["coordinates_hidden"] is False
    assert "FAG" in precision["supported_manufacturers"]
    assert "SKF" in precision["supported_manufacturers"]
    assert precision["statistics"]["active_verified_listings"] == 1
    assert precision["statistics"]["total_free_units"] == 8

    discrete = next(item for item in data["items"] if item["name"] == "Discrete Repairs Pune")
    assert discrete["latitude"] is None
    assert discrete["longitude"] is None
    assert discrete["coordinates_hidden"] is True
    assert discrete["public_contact_email"] is None
    assert discrete["public_contact_phone"] is None


def test_discovery_filters_by_manufacturer_category_city_and_org_type(supplier_env: dict[str, object]) -> None:
    client = cast(TestClient, supplier_env["client"])
    r1 = client.get("/api/v1/suppliers", params={"manufacturer": "FAG", "city": "Nagpur"})
    assert r1.status_code == 200
    assert [i["name"] for i in r1.json()["items"]] == ["Precision Bearings Nagpur"]

    r2 = client.get("/api/v1/suppliers", params={"org_type": "REPAIR_SHOP", "category": "Motors"})
    assert r2.status_code == 200
    assert [i["name"] for i in r2.json()["items"]] == ["Discrete Repairs Pune"]

    r3 = client.get("/api/v1/suppliers", params={"org_type": "ADMIN"})
    assert r3.status_code == 400


def test_pending_and_private_suppliers_hidden_by_id(supplier_env: dict[str, object]) -> None:
    client = cast(TestClient, supplier_env["client"])
    pending_id = cast(UUID, supplier_env["supplier_pending_id"])
    private_id = cast(UUID, supplier_env["supplier_private_id"])
    verified_id = cast(UUID, supplier_env["supplier_verified_id"])

    assert client.get(f"/api/v1/suppliers/{pending_id}").status_code == 404
    assert client.get(f"/api/v1/suppliers/{private_id}").status_code == 404
    assert client.get(f"/api/v1/suppliers/{verified_id}").status_code == 200


def test_supplier_me_update_requires_owner_and_validates_public_contact(supplier_env: dict[str, object]) -> None:
    client = cast(TestClient, supplier_env["client"])
    owner_token = cast(str, supplier_env["owner_token"])
    member_token = cast(str, supplier_env["member_token"])

    r_forbidden = client.patch(
        "/api/v1/suppliers/me",
        headers={"Authorization": f"Bearer {member_token}"},
        json={"public_description": "Unauthorized edit"},
    )
    assert r_forbidden.status_code == 403

    r_bad_contact = client.patch(
        "/api/v1/suppliers/me",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"show_public_contact": True, "public_contact_email": None, "public_contact_phone": None},
    )
    assert r_bad_contact.status_code == 422

    r_ok = client.patch(
        "/api/v1/suppliers/me",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "hide_exact_coordinates": True,
            "is_discoverable": False,
            "supplier_categories": ["Bearings", "Linear Guides", "bearings"],
            "public_description": "Updated supplier summary",
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["hide_exact_coordinates"] is True
    assert body["is_discoverable"] is False
    assert body["latitude"] is None
    assert body["actual_latitude"] == pytest.approx(21.100)
    assert body["supplier_categories"] == ["Bearings", "Linear Guides"]

    # Now hidden from public discovery
    assert client.get("/api/v1/suppliers", params={"city": "Nagpur"}).json()["items"] == []
