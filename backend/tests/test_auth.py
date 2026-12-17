from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from typing import cast

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import Table, create_engine, event, select
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token, verify_password
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.session import get_db
from app.main import app
from app.modules.auth.models import User
from app.modules.organizations.models import Organization


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(_type: PG_UUID, _compiler: object, **_kw: object) -> str:
    return "CHAR(36)"


@compiles(Geography, "sqlite")
def _compile_geography_sqlite(_type: Geography, _compiler: object, **_kw: object) -> str:
    return "TEXT"


def _prepare_sqlite_models() -> None:
    for model in (Organization, User):
        table = cast(Table, model.__table__)
        for col in table.columns:
            if col.server_default is not None:
                text_val = str(getattr(col.server_default, "arg", ""))
                if "gen_random_uuid" in text_val or "now()" in text_val:
                    col.server_default = None
        for idx in list(table.indexes):
            if idx.name == "idx_orgs_location":
                table.indexes.discard(idx)


@pytest.fixture()
def auth_client() -> Generator[tuple[TestClient, sessionmaker[Session], UUID], None, None]:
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

    @event.listens_for(User, "before_insert")
    def _set_user_timestamps(_mapper: object, _conn: object, target: User) -> None:
        now = datetime.now(timezone.utc)
        target.created_at = target.created_at or now
        target.updated_at = target.updated_at or now

    @event.listens_for(User, "before_update")
    def _update_user_timestamp(_mapper: object, _conn: object, target: User) -> None:
        target.updated_at = datetime.now(timezone.utc)

    _prepare_sqlite_models()
    for model in (Organization, User):
        cast(Table, model.__table__).create(bind=engine, checkfirst=True)

    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    org_id = uuid4()
    with TestingSessionLocal() as db:
        db.add(
            Organization(
                id=org_id,
                name="Factory Alpha",
                org_type=OrgType.FACTORY,
                verification_status=VerificationStatus.VERIFIED,
                address="Sector 4, MIHAN SEZ",
                city="Nagpur",
                state="Maharashtra",
                latitude=21.0583,
                longitude=79.0485,
                location="POINT(79.0485 21.0583)",
                contact_email="ops@factoryalpha.example",
                is_synthetic=True,
            )
        )
        db.commit()

    def _override_get_db() -> Generator[Session, None, None]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal, org_id
    app.dependency_overrides.clear()


def test_register_user_hashes_password_and_issues_jwt(
    auth_client: tuple[TestClient, sessionmaker[Session], UUID],
) -> None:
    client, SessionMaker, org_id = auth_client

    res = client.post(
        "/api/auth/register",
        json={
            "organization_id": str(org_id),
            "email": "Aarav@FactoryAlpha.example",
            "password": "StrongPassword123",
            "full_name": "Aarav Deshmukh",
            "role": "ORG_ADMIN",
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["token_type"] == "bearer"
    assert isinstance(data["access_token"], str) and len(data["access_token"]) > 20
    assert data["user"]["email"] == "aarav@factoryalpha.example"
    assert data["user"]["organization_id"] == str(org_id)
    assert "password_hash" not in data["user"]
    assert "password" not in data["user"]

    with SessionMaker() as db:
        db_user = db.execute(select(User).where(User.email == "aarav@factoryalpha.example")).scalar_one()
        assert db_user.password_hash != "StrongPassword123"
        assert db_user.password_hash.startswith("$argon2")
        assert verify_password("StrongPassword123", db_user.password_hash)


def test_register_validation_and_duplicate_checks(
    auth_client: tuple[TestClient, sessionmaker[Session], UUID],
) -> None:
    client, _, org_id = auth_client

    # Unknown organization
    missing_org = client.post(
        "/api/auth/register",
        json={
            "organization_id": str(uuid4()),
            "email": "u1@factoryalpha.example",
            "password": "StrongPassword123",
            "full_name": "User One",
        },
    )
    assert missing_org.status_code == 404
    assert missing_org.json()["error"]["code"] == "ORGANIZATION_NOT_FOUND"

    # Weak password (no digit)
    weak_pw = client.post(
        "/api/auth/register",
        json={
            "organization_id": str(org_id),
            "email": "u2@factoryalpha.example",
            "password": "OnlyLettersPassword",
            "full_name": "User Two",
        },
    )
    assert weak_pw.status_code == 422

    # Disallow self-registering NETWORK_ADMIN
    bad_role = client.post(
        "/api/auth/register",
        json={
            "organization_id": str(org_id),
            "email": "u3@factoryalpha.example",
            "password": "StrongPassword123",
            "full_name": "User Three",
            "role": "NETWORK_ADMIN",
        },
    )
    assert bad_role.status_code == 422

    # Duplicate email
    assert (
        client.post(
            "/api/auth/register",
            json={
                "organization_id": str(org_id),
                "email": "dup@factoryalpha.example",
                "password": "StrongPassword123",
                "full_name": "Dup User",
            },
        ).status_code
        == 201
    )
    dup = client.post(
        "/api/auth/register",
        json={
            "organization_id": str(org_id),
            "email": "DUP@factoryalpha.example",
            "password": "StrongPassword123",
            "full_name": "Dup User",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "EMAIL_EXISTS"


def test_login_and_me_and_token_rejection(
    auth_client: tuple[TestClient, sessionmaker[Session], UUID],
) -> None:
    client, SessionMaker, org_id = auth_client

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_id": str(org_id),
            "email": "ops@factoryalpha.example",
            "password": "FactoryUser99",
            "full_name": "Ops User",
        },
    )
    assert reg.status_code == 201
    user_id = UUID(reg.json()["user"]["id"])

    # Login succeeds
    login_res = client.post(
        "/api/auth/login",
        json={"email": "ops@factoryalpha.example", "password": "FactoryUser99"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["access_token"]

    # /api/auth/me with valid token
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "ops@factoryalpha.example"
    assert me_res.json()["organization"]["name"] == "Factory Alpha"
    assert "password_hash" not in me_res.json()

    # Wrong password vs nonexistent email must return identical generic error
    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "ops@factoryalpha.example", "password": "WrongPassword1"},
    )
    no_user = client.post(
        "/api/auth/login",
        json={"email": "nobody@factoryalpha.example", "password": "WrongPassword1"},
    )
    assert wrong_pw.status_code == 401
    assert no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()
    assert wrong_pw.json()["error"]["code"] == "INVALID_CREDENTIALS"

    # Missing token -> 401
    assert client.get("/api/auth/me").status_code == 401

    # Invalid/tampered token -> 401
    bad_token_res = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert bad_token_res.status_code == 401
    assert bad_token_res.json()["error"]["code"] == "INVALID_TOKEN"

    # Expired token -> 401 TOKEN_EXPIRED
    expired_token = create_access_token(
        user_id=user_id,
        organization_id=org_id,
        role=UserRole.ORG_USER.value,
        expires_delta=timedelta(seconds=-5),
    )
    exp_res = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert exp_res.status_code == 401
    assert exp_res.json()["error"]["code"] == "TOKEN_EXPIRED"

    # Inactive user -> 403 USER_INACTIVE
    with SessionMaker() as db:
        u = db.execute(select(User).where(User.id == user_id)).scalar_one()
        u.is_active = False
        db.commit()

    inactive_login = client.post(
        "/api/auth/login",
        json={"email": "ops@factoryalpha.example", "password": "FactoryUser99"},
    )
    assert inactive_login.status_code == 403
    assert inactive_login.json()["error"]["code"] == "USER_INACTIVE"
