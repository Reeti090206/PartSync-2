from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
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
    UserRole,
    VerificationStatus,
)
from app.db.models import Base, Inventory, Organization, Part, PartAlias, User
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
def stock_env() -> Generator[dict[str, object], None, None]:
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

    for model in (Organization, User, Part, PartAlias, Inventory):
        @event.listens_for(model, "before_insert")
        def _set_ts(_mapper: object, _conn: object, target: object) -> None:
            now = datetime.now(timezone.utc)
            if hasattr(target, "created_at") and getattr(target, "created_at") is None:
                setattr(target, "created_at", now)
            if hasattr(target, "updated_at") and getattr(target, "updated_at") is None:
                setattr(target, "updated_at", now)
            if hasattr(target, "last_verified_at") and getattr(target, "last_verified_at") is None:
                setattr(target, "last_verified_at", now)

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

    now = datetime.now(timezone.utc)
    with TestingSessionLocal() as db:
        buyer_alpha = Organization(
            id=uuid4(),
            name="Factory Alpha MIHAN",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="MIHAN",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.0595,
            longitude=79.0480,
            location="POINT(79.0480 21.0595)",
            contact_email="alpha@mihan.example",
            is_discoverable=False,
        )
        beta_hingna = Organization(
            id=uuid4(),
            name="Factory Beta Hingna",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="Hingna MIDC",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.1190,
            longitude=78.9950,
            location="POINT(78.9950 21.1190)",
            contact_email="beta@hingna.example",
            is_discoverable=True,
        )
        butibori_sup = Organization(
            id=uuid4(),
            name="Industrial Supplies Butibori",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED,
            address="Butibori MIDC",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=20.9200,
            longitude=79.0050,
            location="POINT(79.0050 20.9200)",
            contact_email="sales@butibori.example",
            is_discoverable=True,
        )
        unverified_sup = Organization(
            id=uuid4(),
            name="Unverified Depot",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.PENDING,
            address="Nowhere",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.06,
            longitude=79.05,
            location="POINT(79.05 21.06)",
            contact_email="pending@depot.example",
            is_discoverable=True,
        )
        private_sup = Organization(
            id=uuid4(),
            name="Hidden Factory Stock",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="Private",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.06,
            longitude=79.05,
            location="POINT(79.05 21.06)",
            contact_email="hidden@factory.example",
            is_discoverable=False,
        )
        buyer_user = User(
            id=uuid4(),
            organization_id=buyer_alpha.id,
            email="proc@alpha.example",
            password_hash="hashed",
            full_name="Alpha Buyer",
            role=UserRole.ORG_USER,
        )
        db.add_all([buyer_alpha, beta_hingna, butibori_sup, unverified_sup, private_sup, buyer_user])

        p_2rs = Part(
            id=uuid4(),
            canonical_part_number="6205-2RS",
            name="Deep Groove Ball Bearing 6205-2RS",
            category="Bearings",
            manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "2RS", "unit": "pcs"},
        )
        p_zz = Part(
            id=uuid4(),
            canonical_part_number="6205-ZZ",
            name="Deep Groove Ball Bearing 6205-ZZ",
            category="Bearings",
            manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "ZZ", "unit": "pcs"},
        )
        db.add_all([p_2rs, p_zz])
        db.flush()

        # Hingna: 5 available, 2 reserved => 3 free!
        inv_beta = Inventory(
            id=uuid4(),
            organization_id=beta_hingna.id,
            part_id=p_2rs.id,
            original_part_number="6205-2RS",
            original_name="SKF 6205-2RS",
            available_quantity=5,
            reserved_quantity=2,
            unit_price=Decimal("420.00"),
            currency="INR",
            warehouse_location="PRIVATE-AISLE-7",
            condition=PartCondition.SURPLUS_UNUSED,
            verification_status=InventoryVerificationStatus.VERIFIED,
            last_verified_at=now - timedelta(days=2),
        )
        # Butibori: 8 available, 0 reserved => 8 free!
        inv_butibori = Inventory(
            id=uuid4(),
            organization_id=butibori_sup.id,
            part_id=p_2rs.id,
            original_part_number="6205-2RS",
            original_name="SKF 6205-2RS New Box",
            available_quantity=8,
            reserved_quantity=0,
            unit_price=Decimal("390.00"),
            currency="INR",
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
            last_verified_at=now - timedelta(days=12),
        )
        # Butibori: 4 available, 4 reserved => 0 free (MUST NOT APPEAR)
        inv_butibori_zz_fully_reserved = Inventory(
            id=uuid4(),
            organization_id=butibori_sup.id,
            part_id=p_zz.id,
            original_part_number="6205-ZZ",
            original_name="SKF 6205-ZZ Fully Reserved",
            available_quantity=4,
            reserved_quantity=4,
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        # Hingna: 6205-ZZ available => fuzzy / potential alt test
        inv_beta_zz = Inventory(
            id=uuid4(),
            organization_id=beta_hingna.id,
            part_id=p_zz.id,
            original_part_number="6205-ZZ",
            original_name="SKF 6205-ZZ Shielded Bearing",
            available_quantity=6,
            reserved_quantity=1,
            unit_price=Decimal("360.00"),
            currency="INR",
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        # Unverified inventory on Butibori => MUST NOT APPEAR
        inv_unverified_item = Inventory(
            id=uuid4(),
            organization_id=butibori_sup.id,
            part_id=p_2rs.id,
            original_part_number="6205-2RS",
            original_name="Pending check",
            available_quantity=50,
            reserved_quantity=0,
            condition=PartCondition.REFURBISHED,
            verification_status=InventoryVerificationStatus.PENDING,
        )
        # Unverified org inventory => MUST NOT APPEAR
        inv_unverified_org = Inventory(
            id=uuid4(),
            organization_id=unverified_sup.id,
            part_id=p_2rs.id,
            original_part_number="6205-2RS",
            original_name="Unverified Org Stock",
            available_quantity=20,
            reserved_quantity=0,
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        # Private non-discoverable org inventory => MUST NOT APPEAR
        inv_private_org = Inventory(
            id=uuid4(),
            organization_id=private_sup.id,
            part_id=p_2rs.id,
            original_part_number="6205-2RS",
            original_name="Private Org Stock",
            available_quantity=30,
            reserved_quantity=0,
            condition=PartCondition.NEW,
            verification_status=InventoryVerificationStatus.VERIFIED,
        )
        db.add_all(
            [
                inv_beta,
                inv_butibori,
                inv_butibori_zz_fully_reserved,
                inv_beta_zz,
                inv_unverified_item,
                inv_unverified_org,
                inv_private_org,
            ]
        )
        db.commit()

        token = create_access_token(buyer_user.id, buyer_alpha.id, UserRole.ORG_USER.value)
        p_2rs_id = str(p_2rs.id)

    with TestClient(app) as client:
        yield {"client": client, "token": token, "p_2rs_id": p_2rs_id}

    app.dependency_overrides.clear()
    engine.dispose()


def test_stock_discovery_requires_authentication(stock_env: dict[str, object]) -> None:
    client = cast(TestClient, stock_env["client"])
    resp = client.post("/api/v1/suppliers/stock-discovery", json={"query": "6205-2RS"})
    assert resp.status_code == 401


def test_stock_discovery_exposes_free_qty_only_and_excludes_unverified(stock_env: dict[str, object]) -> None:
    client = cast(TestClient, stock_env["client"])
    token = cast(str, stock_env["token"])

    resp = client.post(
        "/api/v1/suppliers/stock-discovery",
        headers={"Authorization": f"Bearer {token}"},
        json={"query": "6205-2RS", "exact_only": True, "sort_by": "distance"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["exact_match_found"] is True
    assert len(data["items"]) == 2

    first, second = data["items"]
    assert first["supplier"]["name"] == "Factory Beta Hingna"
    assert first["free_quantity"] == 3
    assert first["unit"] == "pcs"
    assert first["freshness_status"] == "FRESH"
    assert second["supplier"]["name"] == "Industrial Supplies Butibori"
    assert second["free_quantity"] == 8
    assert second["freshness_status"] == "RECENT"
    assert first["distance_km"] < second["distance_km"]

    # Reserved/available/warehouse internal fields MUST NOT be exposed
    for item in data["items"]:
        assert "reserved_quantity" not in item
        assert "available_quantity" not in item
        assert "warehouse_location" not in item
        assert "address" not in item["supplier"]


def test_stock_discovery_filters_min_quantity_and_sorts_by_price(stock_env: dict[str, object]) -> None:
    client = cast(TestClient, stock_env["client"])
    token = cast(str, stock_env["token"])

    r_qty = client.get(
        "/api/v1/suppliers/stock-discovery",
        headers={"Authorization": f"Bearer {token}"},
        params={"query": "6205-2RS", "exact_only": True, "min_quantity": 4},
    )
    assert r_qty.status_code == 200
    assert [i["supplier"]["name"] for i in r_qty.json()["items"]] == ["Industrial Supplies Butibori"]

    r_price = client.get(
        "/api/v1/suppliers/stock-discovery",
        headers={"Authorization": f"Bearer {token}"},
        params={"query": "6205-2RS", "exact_only": True, "sort_by": "price"},
    )
    assert r_price.status_code == 200
    assert [Decimal(str(i["unit_price"])) for i in r_price.json()["items"]] == [
        Decimal("390.00"),
        Decimal("420.00"),
    ]


def test_stock_discovery_does_not_treat_fuzzy_or_zz_as_exact_interchangeable(stock_env: dict[str, object]) -> None:
    client = cast(TestClient, stock_env["client"])
    token = cast(str, stock_env["token"])
    p_2rs_id = cast(str, stock_env["p_2rs_id"])

    resp = client.post(
        "/api/v1/suppliers/stock-discovery",
        headers={"Authorization": f"Bearer {token}"},
        json={"query": "6205", "target_part_id": p_2rs_id, "exclude_incompatible": False},
    )
    assert resp.status_code == 200, resp.text
    zz_offers = [i for i in resp.json()["items"] if i["part"]["canonical_part_number"] == "6205-ZZ"]
    assert len(zz_offers) == 1
    assert zz_offers[0]["free_quantity"] == 5
    # Verify seal_type conflict or potential-alt requires engineering validation
    assert zz_offers[0]["compatibility_classification"] != "EXACT"
    assert zz_offers[0]["requires_engineering_validation"] is True or zz_offers[0]["compatibility_classification"] == "INCOMPATIBLE"
