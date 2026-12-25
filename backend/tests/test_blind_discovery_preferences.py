from collections.abc import Generator
from typing import cast
from uuid import UUID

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
from app.db.models import Base, Organization, User
from app.db.session import get_db
from app.main import app
from app.modules.blind_discovery.service import is_org_eligible_for_blind_discovery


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


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: object, _rec: object) -> None:
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda v: v)  # type: ignore[attr-defined]
        dbapi_conn.create_function("AsBinary", 1, lambda v: v)  # type: ignore[attr-defined]
        cursor = dbapi_conn.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    tables = [
        cast(Table, Organization.__table__),
        cast(Table, User.__table__),
    ]
    for tbl in tables:
        tbl.create(bind=engine, checkfirst=True)

    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, class_=Session)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


def _make_org_and_user(
    db: Session,
    *,
    name: str,
    org_type: OrgType = OrgType.FACTORY,
    verification_status: VerificationStatus = VerificationStatus.VERIFIED,
    role: UserRole = UserRole.ORG_ADMIN,
    email: str,
) -> tuple[Organization, User, dict[str, str]]:
    org = Organization(
        name=name,
        org_type=org_type,
        verification_status=verification_status,
        address="Plot 1, MIHAN",
        city="Nagpur",
        state="Maharashtra",
        country="India",
        latitude=21.05,
        longitude=79.04,
        location="POINT(79.04 21.05)",
        contact_email=f"org-{email}",
    )
    db.add(org)
    db.flush()

    user = User(
        organization_id=org.id,
        email=email,
        password_hash="hashed-password",
        full_name=f"User {name}",
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(org)
    db.refresh(user)

    token = create_access_token(
        user_id=user.id,
        organization_id=org.id,
        role=user.role.value,
    )
    return org, user, {"Authorization": f"Bearer {token}"}


def test_preferences_require_auth_and_default_disabled(
    client: TestClient, db_session: Session
) -> None:
    unauth = client.get("/api/v1/blind-discovery/preferences")
    assert unauth.status_code == 401

    org, _user, headers = _make_org_and_user(
        db_session, name="Alpha Factory", email="alpha@example.com"
    )
    res = client.get("/api/v1/blind-discovery/preferences", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["organization_id"] == str(org.id)
    assert body["blind_discovery_enabled"] is False
    assert body["blind_allow_exact_match"] is True
    assert body["blind_allow_potential_match"] is False
    assert body["blind_min_order_quantity"] == 1
    assert body["blind_permitted_categories"] == []
    # Confirm no inventory records are leaked in preferences response
    assert "inventory" not in body
    assert "inventory_items" not in body


def test_admin_can_enable_configure_and_disable_persistently(
    client: TestClient, db_session: Session
) -> None:
    org, _user, headers = _make_org_and_user(
        db_session, name="Beta Factory", email="beta@example.com"
    )

    patch_res = client.patch(
        "/api/v1/blind-discovery/preferences",
        headers=headers,
        json={
            "blind_discovery_enabled": True,
            "blind_allow_exact_match": True,
            "blind_allow_potential_match": True,
            "blind_min_order_quantity": 5,
            "blind_permitted_categories": ["  Bearings ", "bearings", "Seals", ""],
        },
    )
    assert patch_res.status_code == 200
    data = patch_res.json()
    assert data["blind_discovery_enabled"] is True
    assert data["blind_allow_exact_match"] is True
    assert data["blind_allow_potential_match"] is True
    assert data["blind_min_order_quantity"] == 5
    assert data["blind_permitted_categories"] == ["Bearings", "Seals"]

    # Re-fetch from DB to verify persistence
    db_session.expire_all()
    persisted = db_session.get(Organization, UUID(str(org.id)))
    assert persisted is not None
    assert persisted.blind_discovery_enabled is True
    assert persisted.blind_min_order_quantity == 5
    assert persisted.blind_permitted_categories == ["Bearings", "Seals"]

    # Disable participation
    disable_res = client.patch(
        "/api/v1/blind-discovery/preferences",
        headers=headers,
        json={"blind_discovery_enabled": False},
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["blind_discovery_enabled"] is False


def test_validation_rules_for_match_types_and_min_quantity(
    client: TestClient, db_session: Session
) -> None:
    _org, _user, headers = _make_org_and_user(
        db_session, name="Supplier Co", org_type=OrgType.SUPPLIER, email="sup@example.com"
    )

    # Enabling participation with neither exact nor potential allowed must fail
    bad_match = client.patch(
        "/api/v1/blind-discovery/preferences",
        headers=headers,
        json={
            "blind_discovery_enabled": True,
            "blind_allow_exact_match": False,
            "blind_allow_potential_match": False,
        },
    )
    assert bad_match.status_code == 422

    # Zero or negative MOQ must fail
    bad_qty = client.patch(
        "/api/v1/blind-discovery/preferences",
        headers=headers,
        json={"blind_min_order_quantity": 0},
    )
    assert bad_qty.status_code == 422

    # Extra unknown field must fail
    bad_extra = client.patch(
        "/api/v1/blind-discovery/preferences",
        headers=headers,
        json={"unknown_field": True},
    )
    assert bad_extra.status_code == 422


def test_authorization_and_cross_org_isolation(
    client: TestClient, db_session: Session
) -> None:
    org_a, _owner_a, headers_owner_a = _make_org_and_user(
        db_session, name="Org A", email="owner_a@example.com", role=UserRole.ORG_ADMIN
    )
    org_b, _owner_b, headers_owner_b = _make_org_and_user(
        db_session, name="Org B", email="owner_b@example.com", role=UserRole.ORG_ADMIN
    )
    _admin_org, _net_admin, headers_net_admin = _make_org_and_user(
        db_session,
        name="Governance",
        org_type=OrgType.ADMIN,
        email="netadmin@example.com",
        role=UserRole.NETWORK_ADMIN,
    )

    # Same-org ORG_USER can read but CANNOT modify
    member_a = User(
        organization_id=org_a.id,
        email="member_a@example.com",
        password_hash="hashed-password",
        full_name="Member A",
        role=UserRole.ORG_USER,
    )
    db_session.add(member_a)
    db_session.commit()
    member_headers = {
        "Authorization": f"Bearer {create_access_token(user_id=member_a.id, organization_id=org_a.id, role=member_a.role.value)}"
    }

    assert client.get("/api/v1/blind-discovery/preferences", headers=member_headers).status_code == 200
    assert (
        client.patch(
            "/api/v1/blind-discovery/preferences",
            headers=member_headers,
            json={"blind_discovery_enabled": True},
        ).status_code
        == 403
    )

    # Cross-org ORG_ADMIN cannot read or modify another org's settings
    assert (
        client.get(
            f"/api/v1/organizations/{org_a.id}/blind-discovery/preferences",
            headers=headers_owner_b,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a.id}/blind-discovery/preferences",
            headers=headers_owner_b,
            json={"blind_discovery_enabled": True},
        ).status_code
        == 403
    )

    # NETWORK_ADMIN can inspect & update non-admin org settings
    assert (
        client.patch(
            f"/api/v1/organizations/{org_b.id}/blind-discovery/preferences",
            headers=headers_net_admin,
            json={"blind_discovery_enabled": True},
        ).status_code
        == 200
    )

    # Admin org itself cannot opt into blind discovery
    assert (
        client.patch(
            "/api/v1/blind-discovery/preferences",
            headers=headers_net_admin,
            json={"blind_discovery_enabled": True},
        ).status_code
        == 422
    )

    # Own org owner still works
    assert (
        client.patch(
            f"/api/v1/organizations/{org_a.id}/blind-discovery/preferences",
            headers=headers_owner_a,
            json={"blind_discovery_enabled": True},
        ).status_code
        == 200
    )


def test_eligibility_helper_excludes_disabled_and_unmatched_orgs(
    db_session: Session,
) -> None:
    org, _user, _headers = _make_org_and_user(
        db_session, name="Eligibility Org", email="elig@example.com"
    )
    # Disabled by default -> excluded
    assert is_org_eligible_for_blind_discovery(org) is False

    org.blind_discovery_enabled = True
    org.blind_allow_exact_match = True
    org.blind_allow_potential_match = False
    org.blind_min_order_quantity = 4
    org.blind_permitted_categories = ["Bearings"]
    db_session.commit()
    db_session.refresh(org)

    assert (
        is_org_eligible_for_blind_discovery(
            org, match_type="EXACT", requested_quantity=4, category="bearings"
        )
        is True
    )
    # Potential match disallowed
    assert (
        is_org_eligible_for_blind_discovery(
            org, match_type="POTENTIAL_ALTERNATIVE", requested_quantity=4, category="Bearings"
        )
        is False
    )
    # Below minimum order quantity
    assert (
        is_org_eligible_for_blind_discovery(
            org, match_type="EXACT", requested_quantity=3, category="Bearings"
        )
        is False
    )
    # Disallowed category
    assert (
        is_org_eligible_for_blind_discovery(
            org, match_type="EXACT", requested_quantity=5, category="Motors"
        )
        is False
    )
    # Unverified org excluded even if enabled
    org.verification_status = VerificationStatus.PENDING
    assert (
        is_org_eligible_for_blind_discovery(
            org, match_type="EXACT", requested_quantity=5, category="Bearings"
        )
        is False
    )
