from collections.abc import Generator
from datetime import datetime, timezone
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
from app.db.session import get_db
from app.main import app
from app.db.models import Base
from app.modules.auth.models import User
from app.modules.imports.models import InventoryImport
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part
from app.modules.organizations.models import Organization, VerificationLog
from app.modules.procurement.models import PartRequest, Reservation, SupplierOffer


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
def rbac_env() -> Generator[dict[str, object], None, None]:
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

    # Seed Factory A, Factory B, Supplier A, Supplier B, Network Admin, canonical part, and inventory
    fa_id, fb_id, sa_id, sb_id, admin_org_id = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    fa_owner_id, fa_member_id, fb_owner_id, sa_owner_id, sb_owner_id, net_admin_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    part_id = uuid4()
    fa_inv_id, fb_inv_id, sb_inv_id = uuid4(), uuid4(), uuid4()

    with TestingSessionLocal() as db:
        orgs = [
            Organization(
                id=fa_id, name="Factory Alpha", org_type=OrgType.FACTORY,
                verification_status=VerificationStatus.VERIFIED, address="MIHAN", city="Nagpur",
                state="MH", latitude=21.05, longitude=79.04, location="POINT(79.04 21.05)",
                contact_email="fa@example.com", is_synthetic=True,
            ),
            Organization(
                id=fb_id, name="Factory Beta", org_type=OrgType.FACTORY,
                verification_status=VerificationStatus.VERIFIED, address="Hingna", city="Nagpur",
                state="MH", latitude=21.11, longitude=78.99, location="POINT(78.99 21.11)",
                contact_email="fb@example.com", is_synthetic=True,
            ),
            Organization(
                id=sa_id, name="Supplier A", org_type=OrgType.SUPPLIER,
                verification_status=VerificationStatus.VERIFIED, address="Butibori 1", city="Nagpur",
                state="MH", latitude=20.93, longitude=78.99, location="POINT(78.99 20.93)",
                contact_email="sa@example.com", is_synthetic=True,
            ),
            Organization(
                id=sb_id, name="Supplier B", org_type=OrgType.SUPPLIER,
                verification_status=VerificationStatus.PENDING, address="Butibori 2", city="Nagpur",
                state="MH", latitude=20.94, longitude=79.00, location="POINT(79.00 20.94)",
                contact_email="sb@example.com", is_synthetic=True,
            ),
            Organization(
                id=admin_org_id, name="PartSync Admin", org_type=OrgType.ADMIN,
                verification_status=VerificationStatus.VERIFIED, address="HQ", city="Nagpur",
                state="MH", latitude=21.14, longitude=79.08, location="POINT(79.08 21.14)",
                contact_email="admin@example.com", is_synthetic=True,
            ),
        ]
        db.add_all(orgs)

        users = [
            User(id=fa_owner_id, organization_id=fa_id, email="fa_owner@example.com", password_hash="h", full_name="FA Owner", role=UserRole.ORG_ADMIN),
            User(id=fa_member_id, organization_id=fa_id, email="fa_member@example.com", password_hash="h", full_name="FA Member", role=UserRole.ORG_USER),
            User(id=fb_owner_id, organization_id=fb_id, email="fb_owner@example.com", password_hash="h", full_name="FB Owner", role=UserRole.ORG_ADMIN),
            User(id=sa_owner_id, organization_id=sa_id, email="sa_owner@example.com", password_hash="h", full_name="SA Owner", role=UserRole.ORG_ADMIN),
            User(id=sb_owner_id, organization_id=sb_id, email="sb_owner@example.com", password_hash="h", full_name="SB Owner", role=UserRole.ORG_ADMIN),
            User(id=net_admin_id, organization_id=admin_org_id, email="netadmin@example.com", password_hash="h", full_name="Net Admin", role=UserRole.NETWORK_ADMIN),
        ]
        db.add_all(users)

        db.add(
            Part(
                id=part_id,
                canonical_part_number="6205-2RS",
                name="Deep Groove Ball Bearing 6205-2RS",
                category="Bearings",
                specs="{}",
                is_synthetic=True,
            )
        )
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                Inventory(
                    id=fa_inv_id, organization_id=fa_id, part_id=part_id,
                    original_name="FA Bearing", available_quantity=2, reserved_quantity=0,
                    unit_price=Decimal("400.00"), condition=PartCondition.NEW,
                    verification_status=InventoryVerificationStatus.VERIFIED, last_verified_at=now,
                ),
                Inventory(
                    id=fb_inv_id, organization_id=fb_id, part_id=part_id,
                    original_name="FB Bearing Secret", available_quantity=3, reserved_quantity=0,
                    unit_price=Decimal("420.00"), condition=PartCondition.NEW,
                    verification_status=InventoryVerificationStatus.VERIFIED, last_verified_at=now,
                ),
                Inventory(
                    id=sb_inv_id, organization_id=sb_id, part_id=part_id,
                    original_name="SB Bearing", available_quantity=8, reserved_quantity=0,
                    unit_price=Decimal("395.00"), condition=PartCondition.NEW,
                    verification_status=InventoryVerificationStatus.VERIFIED, last_verified_at=now,
                ),
            ]
        )
        db.commit()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield {
            "client": client,
            "fa_id": fa_id,
            "fb_id": fb_id,
            "sb_id": sb_id,
            "fa_inv_id": fa_inv_id,
            "fb_inv_id": fb_inv_id,
            "sb_inv_id": sb_inv_id,
            "fa_owner_token": create_access_token(fa_owner_id, fa_id, UserRole.ORG_ADMIN.value),
            "fa_member_token": create_access_token(fa_member_id, fa_id, UserRole.ORG_USER.value),
            "sa_owner_token": create_access_token(sa_owner_id, sa_id, UserRole.ORG_ADMIN.value),
            "net_admin_token": create_access_token(net_admin_id, admin_org_id, UserRole.NETWORK_ADMIN.value),
        }
    app.dependency_overrides.clear()


def test_factory_a_cannot_read_or_update_factory_b_private_inventory(rbac_env: dict[str, object]) -> None:
    client = cast(TestClient, rbac_env["client"])
    fa_headers = {"Authorization": f"Bearer {rbac_env['fa_owner_token']}"}
    fb_inv_id = rbac_env["fb_inv_id"]

    # Listing /inventory only returns Factory A's own record (ignores any client-supplied org_id)
    list_res = client.get(f"/api/v1/inventory?organization_id={rbac_env['fb_id']}", headers=fa_headers)
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["id"] == str(rbac_env["fa_inv_id"])

    # Direct read of Factory B's inventory -> 403
    read_res = client.get(f"/api/v1/inventory/{fb_inv_id}", headers=fa_headers)
    assert read_res.status_code == 403
    assert read_res.json()["error"]["code"] == "CROSS_ORGANIZATION_ACCESS_DENIED"

    # Direct update of Factory B's inventory -> 403
    patch_res = client.patch(
        f"/api/v1/inventory/{fb_inv_id}",
        json={"available_quantity": 99},
        headers=fa_headers,
    )
    assert patch_res.status_code == 403
    assert patch_res.json()["error"]["code"] == "CROSS_ORGANIZATION_ACCESS_DENIED"


def test_supplier_a_cannot_modify_supplier_b_records(rbac_env: dict[str, object]) -> None:
    client = cast(TestClient, rbac_env["client"])
    sa_headers = {"Authorization": f"Bearer {rbac_env['sa_owner_token']}"}
    sb_id = rbac_env["sb_id"]
    sb_inv_id = rbac_env["sb_inv_id"]

    assert (
        client.patch(
            f"/api/v1/organizations/{sb_id}",
            json={"city": "Mumbai"},
            headers=sa_headers,
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/inventory/{sb_inv_id}",
            json={"available_quantity": 0},
            headers=sa_headers,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/inventory/{sb_inv_id}", headers=sa_headers).status_code == 403


def test_members_cannot_perform_owner_only_operations(rbac_env: dict[str, object]) -> None:
    client = cast(TestClient, rbac_env["client"])
    member_headers = {"Authorization": f"Bearer {rbac_env['fa_member_token']}"}
    owner_headers = {"Authorization": f"Bearer {rbac_env['fa_owner_token']}"}
    fa_inv_id = rbac_env["fa_inv_id"]

    # Member cannot update organization profile
    assert (
        client.patch("/api/v1/organizations/me", json={"city": "Pune"}, headers=member_headers).status_code
        == 403
    )

    # Member cannot delete inventory (owner-only)
    assert client.delete(f"/api/v1/inventory/{fa_inv_id}", headers=member_headers).status_code == 403

    # Owner CAN delete own inventory
    assert client.delete(f"/api/v1/inventory/{fa_inv_id}", headers=owner_headers).status_code == 204


def test_admin_endpoints_enforced_for_unauthorized_vs_authorized_admins(rbac_env: dict[str, object]) -> None:
    client = cast(TestClient, rbac_env["client"])
    sb_id = rbac_env["sb_id"]

    # Unauthenticated -> 401
    assert (
        client.post(
            f"/api/v1/admin/organizations/{sb_id}/verify",
            json={"new_status": "VERIFIED"},
        ).status_code
        == 401
    )

    # Member & Owner -> 403
    for token_key in ("fa_member_token", "fa_owner_token"):
        headers = {"Authorization": f"Bearer {rbac_env[token_key]}"}
        assert (
            client.post(
                f"/api/v1/admin/organizations/{sb_id}/verify",
                json={"new_status": "VERIFIED"},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            client.get(f"/api/v1/admin/organizations/{sb_id}/verification-logs", headers=headers).status_code
            == 403
        )

    # Authorized NETWORK_ADMIN -> 200
    admin_headers = {"Authorization": f"Bearer {rbac_env['net_admin_token']}"}
    verify_res = client.post(
        f"/api/v1/admin/organizations/{sb_id}/verify",
        json={"new_status": "VERIFIED", "reason": "Approved by Network Admin"},
        headers=admin_headers,
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["verification_status"] == "VERIFIED"

    logs_res = client.get(f"/api/v1/admin/organizations/{sb_id}/verification-logs", headers=admin_headers)
    assert logs_res.status_code == 200
    assert len(logs_res.json()) == 1
