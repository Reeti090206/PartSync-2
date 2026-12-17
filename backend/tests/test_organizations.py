from collections.abc import Generator
from datetime import datetime, timezone
from uuid import UUID, uuid4

from typing import cast

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.session import get_db
from app.main import app
from app.modules.auth.models import User
from app.modules.organizations.models import Organization, VerificationLog


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(_type: PG_UUID, _compiler: object, **_kw: object) -> str:
    return "CHAR(36)"


@compiles(Geography, "sqlite")
def _compile_geography_sqlite(_type: Geography, _compiler: object, **_kw: object) -> str:
    return "TEXT"


def _strip_pg_server_defaults_for_sqlite() -> None:
    for model in (Organization, User, VerificationLog):
        table = cast(Table, model.__table__)
        for col in table.columns:
            if col.server_default is not None:
                text_val = str(getattr(col.server_default, "arg", ""))
                if "gen_random_uuid" in text_val or "now()" in text_val:
                    col.server_default = None
        # Remove PostgreSQL-specific GiST index for SQLite test DDL
        for idx in list(table.indexes):
            if idx.name == "idx_orgs_location":
                table.indexes.discard(idx)


@pytest.fixture()
def org_client() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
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

    @event.listens_for(Organization, "before_insert")
    def _set_org_timestamps(_mapper: object, _conn: object, target: Organization) -> None:
        now = datetime.now(timezone.utc)
        target.created_at = target.created_at or now
        target.updated_at = target.updated_at or now

    @event.listens_for(Organization, "before_update")
    def _update_org_timestamp(_mapper: object, _conn: object, target: Organization) -> None:
        target.updated_at = datetime.now(timezone.utc)

    @event.listens_for(User, "before_insert")
    def _set_user_timestamps(_mapper: object, _conn: object, target: User) -> None:
        now = datetime.now(timezone.utc)
        target.created_at = target.created_at or now
        target.updated_at = target.updated_at or now

    @event.listens_for(VerificationLog, "before_insert")
    def _set_log_timestamp(_mapper: object, _conn: object, target: VerificationLog) -> None:
        target.created_at = target.created_at or datetime.now(timezone.utc)

    _strip_pg_server_defaults_for_sqlite()
    for model in (Organization, User, VerificationLog):
        cast(Table, model.__table__).create(bind=engine, checkfirst=True)

    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal
    app.dependency_overrides.clear()


def _sample_org_payload(
    name: str = "Factory Alpha",
    org_type: str = "factory",
    city: str = "Nagpur",
) -> dict:
    return {
        "name": name,
        "org_type": org_type,
        "address": "Sector 4, MIHAN SEZ",
        "city": city,
        "state": "Maharashtra",
        "country": "India",
        "postal_code": "441108",
        "latitude": 21.0583,
        "longitude": 79.0485,
        "contact_email": "ops@factoryalpha.example",
        "contact_phone": "+91-712-1111111",
        "is_synthetic": True,
    }


def test_register_factory_supplier_and_repair_shop(
    org_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _ = org_client

    for name, org_type, expected in [
        ("Factory Alpha", "factory", "FACTORY"),
        ("Industrial Supplies", "supplier", "SUPPLIER"),
        ("Nagpur Motors Repair", "repair_shop", "REPAIR_SHOP"),
    ]:
        res = client.post("/api/v1/organizations", json=_sample_org_payload(name=name, org_type=org_type))
        assert res.status_code == 201, res.text
        data = res.json()
        assert data["org_type"] == expected
        assert data["verification_status"] == "PENDING"
        assert data["contact_email"] == "ops@factoryalpha.example"


def test_register_validation_rejects_admin_invalid_coords_and_duplicates(
    org_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _ = org_client

    # Cannot register ADMIN via public registration
    bad_type = _sample_org_payload(name="Admin Org", org_type="admin")
    assert client.post("/api/v1/organizations", json=bad_type).status_code == 422

    # Invalid latitude
    bad_coords = _sample_org_payload(name="Bad Coords", org_type="factory")
    bad_coords["latitude"] = 120.0
    assert client.post("/api/v1/organizations", json=bad_coords).status_code == 422

    # Duplicate (name, city)
    first = client.post("/api/v1/organizations", json=_sample_org_payload(name="Factory Alpha", org_type="factory"))
    assert first.status_code == 201
    dup = client.post("/api/v1/organizations", json=_sample_org_payload(name="factory alpha", org_type="factory"))
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "ORGANIZATION_EXISTS"


def test_visibility_and_admin_verification_workflow(
    org_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, SessionMaker = org_client

    reg = client.post("/api/v1/organizations", json=_sample_org_payload(name="Factory Beta", org_type="factory"))
    org_id = reg.json()["id"]

    # Seed a NETWORK_ADMIN user ID for verification log FK
    admin_id = uuid4()
    with SessionMaker() as db:
        admin_org = Organization(
            id=uuid4(),
            name="PartSync Network",
            org_type=OrgType.ADMIN,
            verification_status=VerificationStatus.VERIFIED,
            address="HQ",
            city="Nagpur",
            state="Maharashtra",
            latitude=21.14,
            longitude=79.08,
            location="POINT(79.08 21.14)",
            contact_email="admin@partsync.example",
        )
        db.add(admin_org)
        db.add(
            User(
                id=admin_id,
                organization_id=admin_org.id,
                email="netadmin@partsync.example",
                password_hash="hashed",
                full_name="Network Admin",
                role=UserRole.NETWORK_ADMIN,
            )
        )
        db.commit()

    # Anonymous user cannot view unverified org detail
    assert client.get(f"/api/v1/organizations/{org_id}").status_code == 403

    # Owning org member can view full private detail even while PENDING
    member_id = uuid4()
    with SessionMaker() as db:
        db.add(
            User(
                id=member_id,
                organization_id=UUID(org_id),
                email="member@factorybeta.example",
                password_hash="hashed",
                full_name="Beta Member",
                role=UserRole.ORG_USER,
            )
        )
        db.commit()

    member_token = create_access_token(member_id, UUID(org_id), UserRole.ORG_USER.value)
    owner_res = client.get(
        f"/api/v1/organizations/{org_id}",
        headers={"Authorization": f"Bearer {member_token}"},
    )
    assert owner_res.status_code == 200
    assert "contact_email" in owner_res.json()
    assert "address" in owner_res.json()

    # Non-admin cannot verify
    org_admin_id = uuid4()
    with SessionMaker() as db:
        db.add(
            User(
                id=org_admin_id,
                organization_id=UUID(org_id),
                email="owner@factorybeta.example",
                password_hash="hashed",
                full_name="Beta Owner",
                role=UserRole.ORG_ADMIN,
            )
        )
        db.commit()

    org_admin_token = create_access_token(org_admin_id, UUID(org_id), UserRole.ORG_ADMIN.value)
    non_admin_verify = client.post(
        f"/api/v1/admin/organizations/{org_id}/verify",
        json={"new_status": "VERIFIED", "reason": "Self verify attempt"},
        headers={"Authorization": f"Bearer {org_admin_token}"},
    )
    assert non_admin_verify.status_code == 403

    # NETWORK_ADMIN verifies organization
    admin_token = create_access_token(admin_id, admin_id, UserRole.NETWORK_ADMIN.value)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    verify_res = client.post(
        f"/api/v1/admin/organizations/{org_id}/verify",
        json={"new_status": "VERIFIED", "reason": "Documents verified"},
        headers=admin_headers,
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["verification_status"] == "VERIFIED"

    # Public caller now sees OrganizationPublic (without private contact_email/address)
    pub_res = client.get(f"/api/v1/organizations/{org_id}")
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert pub_data["name"] == "Factory Beta"
    assert "contact_email" not in pub_data
    assert "address" not in pub_data

    # Verification log recorded
    logs_res = client.get(
        f"/api/v1/admin/organizations/{org_id}/verification-logs",
        headers=admin_headers,
    )
    assert logs_res.status_code == 200
    logs = logs_res.json()
    assert len(logs) == 1
    assert logs[0]["previous_status"] == "PENDING"
    assert logs[0]["new_status"] == "VERIFIED"
    assert UUID(logs[0]["admin_user_id"]) == admin_id


def test_list_and_update_authorization_rules(
    org_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, SessionMaker = org_client

    reg = client.post("/api/v1/organizations", json=_sample_org_payload(name="Butibori Spares", org_type="supplier"))
    org_id = reg.json()["id"]

    # Seed users for JWT auth
    net_admin_id = uuid4()
    member_id = uuid4()
    owner_id = uuid4()
    with SessionMaker() as db:
        admin_org = Organization(
            id=uuid4(),
            name="Admin HQ",
            org_type=OrgType.ADMIN,
            verification_status=VerificationStatus.VERIFIED,
            address="HQ",
            city="Nagpur",
            state="Maharashtra",
            latitude=21.14,
            longitude=79.08,
            location="POINT(79.08 21.14)",
            contact_email="hq@partsync.example",
        )
        db.add(admin_org)
        db.add(
            User(
                id=net_admin_id,
                organization_id=admin_org.id,
                email="netadmin2@partsync.example",
                password_hash="hashed",
                full_name="Net Admin",
                role=UserRole.NETWORK_ADMIN,
            )
        )
        db.add(
            User(
                id=member_id,
                organization_id=UUID(org_id),
                email="member@butibori.example",
                password_hash="hashed",
                full_name="Member",
                role=UserRole.ORG_USER,
            )
        )
        db.add(
            User(
                id=owner_id,
                organization_id=UUID(org_id),
                email="owner@butibori.example",
                password_hash="hashed",
                full_name="Owner",
                role=UserRole.ORG_ADMIN,
            )
        )
        db.commit()

    net_admin_token = create_access_token(net_admin_id, UUID(org_id), UserRole.NETWORK_ADMIN.value)
    member_token = create_access_token(member_id, UUID(org_id), UserRole.ORG_USER.value)
    owner_token = create_access_token(owner_id, UUID(org_id), UserRole.ORG_ADMIN.value)

    # Anonymous listing cannot filter PENDING
    assert client.get("/api/v1/organizations?verification_status=PENDING").status_code == 403

    # NETWORK_ADMIN can filter PENDING
    admin_list = client.get(
        "/api/v1/organizations?verification_status=PENDING&city=nagpur",
        headers={"Authorization": f"Bearer {net_admin_token}"},
    )
    assert admin_list.status_code == 200
    assert admin_list.json()["total"] == 1

    # Unauthenticated update -> 401
    assert client.patch(f"/api/v1/organizations/{org_id}", json={"city": "Pune"}).status_code == 401

    # ORG_USER (member) cannot update -> 403
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}",
            json={"city": "Pune"},
            headers={"Authorization": f"Bearer {member_token}"},
        ).status_code
        == 403
    )

    # Owning ORG_ADMIN (owner) can update via /me
    upd = client.patch(
        "/api/v1/organizations/me",
        json={"address": "Plot B-22, Butibori MIDC", "latitude": 20.9312, "longitude": 78.9951},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert upd.status_code == 200
    assert upd.json()["address"] == "Plot B-22, Butibori MIDC"
    assert upd.json()["latitude"] == 20.9312
