from collections.abc import Generator
from datetime import datetime, timezone
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.models import Base, Organization, User
from app.db.session import get_db
from app.main import app
from app.modules.suppliers.geo import haversine_km, pg_distance_km_expr, pg_within_radius_expr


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
def geo_env() -> Generator[dict[str, object], None, None]:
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

    for model in (Organization, User):
        @event.listens_for(model, "before_insert")
        def _set_ts(_mapper: object, _conn: object, target: object) -> None:
            now = datetime.now(timezone.utc)
            if hasattr(target, "created_at") and getattr(target, "created_at") is None:
                setattr(target, "created_at", now)
            if hasattr(target, "updated_at") and getattr(target, "updated_at") is None:
                setattr(target, "updated_at", now)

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
        # Buyer in MIHAN Nagpur (21.0595, 79.0480)
        buyer_mihan = Organization(
            id=uuid4(),
            name="Factory Alpha MIHAN",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="MIHAN SEZ Sector 3",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.0595,
            longitude=79.0480,
            location="POINT(79.0480 21.0595)",
            contact_email="alpha@mihan.example",
            is_discoverable=False,
        )
        # Closer supplier: Hingna MIDC (~8.4 km from MIHAN)
        hingna = Organization(
            id=uuid4(),
            name="Factory Beta Hingna",
            org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED,
            address="Hingna MIDC Plot 4",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.1190,
            longitude=78.9950,
            location="POINT(78.9950 21.1190)",
            contact_email="beta@hingna.example",
            is_discoverable=True,
            hide_exact_coordinates=False,
        )
        # Medium supplier: Butibori MIDC (~16 km from MIHAN) with hidden exact coords
        butibori = Organization(
            id=uuid4(),
            name="Industrial Supplies Butibori",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED,
            address="Secret Warehouse 18 Butibori",
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=20.9200,
            longitude=79.0050,
            location="POINT(79.0050 20.9200)",
            contact_email="sales@butibori.example",
            is_discoverable=True,
            hide_exact_coordinates=True,
        )
        # Distant supplier: Pune (~590 km away)
        pune = Organization(
            id=uuid4(),
            name="Pune Spares Hub",
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED,
            address="Bhosari MIDC",
            city="Pune",
            state="Maharashtra",
            country="India",
            latitude=18.6298,
            longitude=73.8472,
            location="POINT(73.8472 18.6298)",
            contact_email="sales@pune.example",
            is_discoverable=True,
        )
        buyer_user = User(
            id=uuid4(),
            organization_id=buyer_mihan.id,
            email="buyer@mihan.example",
            password_hash="hashed",
            full_name="Buyer One",
            role=UserRole.ORG_USER,
        )
        db.add_all([buyer_mihan, hingna, butibori, pune, buyer_user])
        db.commit()

        buyer_token = create_access_token(buyer_user.id, buyer_mihan.id, UserRole.ORG_USER.value)

    with TestClient(app) as client:
        yield {"client": client, "buyer_token": buyer_token}

    app.dependency_overrides.clear()
    engine.dispose()


def test_nearby_radius_filtering_and_distance_sorting(geo_env: dict[str, object]) -> None:
    client = cast(TestClient, geo_env["client"])
    resp = client.get(
        "/api/v1/suppliers/nearby",
        params={"lat": 21.0595, "lon": 79.0480, "radius_km": 50},
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [item["name"] for item in items] == [
        "Factory Beta Hingna",
        "Industrial Supplies Butibori",
    ]
    # Closer one comes first
    assert items[0]["distance_km"] < items[1]["distance_km"]
    # Exact coordinates visible for Hingna, hidden for Butibori
    assert items[0]["latitude"] == pytest.approx(21.1190)
    assert items[1]["coordinates_hidden"] is True
    assert items[1]["latitude"] is None
    assert items[1]["longitude"] is None
    assert items[1]["distance_km"] == float(round(haversine_km(21.0595, 79.0480, 20.9200, 79.0050)))


def test_nearby_uses_authenticated_buyer_location(geo_env: dict[str, object]) -> None:
    client = cast(TestClient, geo_env["client"])
    token = cast(str, geo_env["buyer_token"])
    resp = client.get(
        "/api/v1/suppliers/nearby",
        headers={"Authorization": f"Bearer {token}"},
        params={"radius_km": 50, "use_my_location": True},
    )
    assert resp.status_code == 200
    names = [i["name"] for i in resp.json()["items"]]
    assert names == ["Factory Beta Hingna", "Industrial Supplies Butibori"]


def test_city_fallback_without_coordinates_and_validation_errors(geo_env: dict[str, object]) -> None:
    client = cast(TestClient, geo_env["client"])
    r_city = client.get("/api/v1/suppliers", params={"city": "Pune"})
    assert r_city.status_code == 200
    assert [i["name"] for i in r_city.json()["items"]] == ["Pune Spares Hub"]

    r_half = client.get("/api/v1/suppliers", params={"lat": 21.05})
    assert r_half.status_code == 422

    r_radius_no_ref = client.get("/api/v1/suppliers/nearby", params={"radius_km": 50, "use_my_location": False})
    assert r_radius_no_ref.status_code == 422


def test_postgis_expressions_compile_for_postgresql_dialect() -> None:
    stmt = (
        select(Organization.id, pg_distance_km_expr(21.0595, 79.0480).label("distance_km"))
        .where(pg_within_radius_expr(21.0595, 79.0480, 50.0))
        .order_by("distance_km")
    )
    compiled = str(stmt.compile(dialect=postgresql.dialect()))
    assert "ST_DWithin" in compiled
    assert "ST_Distance" in compiled
    assert "ST_SetSRID" in compiled
    assert "ST_MakePoint" in compiled
    assert "organizations.location" in compiled
