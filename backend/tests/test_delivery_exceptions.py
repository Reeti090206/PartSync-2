from collections.abc import Generator
from datetime import datetime, timezone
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
from app.db.enums import OrgType, UserRole, VerificationStatus
from app.db.models import Base, Organization, Part, User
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
def exc_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec):
        dbapi_conn.cursor().execute("PRAGMA foreign_keys=ON")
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
            id=uuid4(), name="Alpha", org_type=OrgType.FACTORY, verification_status=VerificationStatus.VERIFIED,
            address="MIHAN", city="Nagpur", state="MH", country="India", latitude=21.05, longitude=79.04,
            location="POINT(79.04 21.05)", contact_email="a@example.com",
        )
        sup = Organization(
            id=uuid4(), name="Butibori", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Butibori", city="Nagpur", state="MH", country="India", latitude=20.92, longitude=79.00,
            location="POINT(79.00 20.92)", contact_email="s@example.com",
        )
        outsider = Organization(
            id=uuid4(), name="Outsider", org_type=OrgType.SUPPLIER, verification_status=VerificationStatus.VERIFIED,
            address="Pune", city="Pune", state="MH", country="India", latitude=18.5, longitude=73.8,
            location="POINT(73.8 18.5)", contact_email="o@example.com",
        )
        b_u = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
        s_u = User(id=uuid4(), organization_id=sup.id, email="s@a.com", password_hash="x", full_name="S", role=UserRole.ORG_ADMIN)
        o_u = User(id=uuid4(), organization_id=outsider.id, email="o@a.com", password_hash="x", full_name="O", role=UserRole.ORG_ADMIN)
        part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing", category="Bearings")
        db.add_all([buyer, sup, outsider, b_u, s_u, o_u, part])
        db.commit()

        data = {
            "sup_id": str(sup.id),
            "part_id": str(part.id),
            "b_tok": create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value),
            "s_tok": create_access_token(s_u.id, sup.id, UserRole.ORG_ADMIN.value),
            "o_tok": create_access_token(o_u.id, outsider.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_delivery_exception_reporting_resolution_permissions_and_notifications(exc_env: dict[str, object]) -> None:
    client = cast(TestClient, exc_env["client"])
    b_tok = cast(str, exc_env["b_tok"])
    s_tok = cast(str, exc_env["s_tok"])
    o_tok = cast(str, exc_env["o_tok"])

    po_id = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={
            "supplier_organization_id": exc_env["sup_id"],
            "part_id": exc_env["part_id"],
            "quantity": 6,
            "unit_price": "400.00",
            "submit_immediately": True,
        },
    ).json()["id"]
    client.post(f"/api/v1/purchase-orders/{po_id}/transition", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "ACKNOWLEDGED"})
    ship_id = client.post(
        "/api/v1/shipments",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"purchase_order_id": po_id, "items": [{"quantity": 6}], "dispatch_immediately": True},
    ).json()["id"]

    # Buyer cannot cancel supplier shipment via exception (403)
    assert client.post(
        f"/api/v1/shipments/{ship_id}/exceptions",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"exception_type": "CANCELLED", "severity": "HIGH", "description": "Buyer trying cancel", "update_shipment_status": True},
    ).status_code == 403

    # Supplier reports DELAYED -> updates status + notifies buyer
    r_delay = client.post(
        f"/api/v1/shipments/{ship_id}/exceptions",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"exception_type": "DELAYED", "severity": "MEDIUM", "description": "Heavy rain detour on NH44", "update_shipment_status": True},
    )
    assert r_delay.status_code == 201, r_delay.text
    assert r_delay.json()["status"] == "DELAYED"
    exc_id = r_delay.json()["exceptions"][0]["id"]

    # Buyer received exception notification
    b_notifs = client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {b_tok}"}).json()
    assert any(n["notification_type"] == "DELIVERY_EXCEPTION_REPORTED" for n in b_notifs["items"])

    # Buyer reports DAMAGED parcel without altering PO ordered qty
    r_dmg = client.post(
        f"/api/v1/shipments/{ship_id}/exceptions",
        headers={"Authorization": f"Bearer {b_tok}"},
        json={"exception_type": "DAMAGED", "severity": "HIGH", "description": "Outer carton crushed on pallet 1"},
    )
    assert r_dmg.status_code == 201
    assert len(r_dmg.json()["exceptions"]) == 2
    assert client.get(f"/api/v1/purchase-orders/{po_id}/fulfilment", headers={"Authorization": f"Bearer {b_tok}"}).json()["total_ordered_quantity"] == 6

    # Outsider cannot read or resolve exceptions (403)
    assert client.get(f"/api/v1/shipments/{ship_id}/exceptions", headers={"Authorization": f"Bearer {o_tok}"}).status_code == 403
    assert client.post(
        f"/api/v1/shipments/{ship_id}/exceptions/{exc_id}/resolve",
        headers={"Authorization": f"Bearer {o_tok}"},
        json={"status": "RESOLVED", "resolution_notes": "Hijack"},
    ).status_code == 403

    # Supplier resolves and closes exception
    r_res = client.post(
        f"/api/v1/shipments/{ship_id}/exceptions/{exc_id}/resolve",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"status": "CLOSED", "resolution_notes": "Route cleared and ETA updated"},
    )
    assert r_res.status_code == 200
    assert r_res.json()["status"] == "CLOSED"

    # Closed exception cannot be reopened arbitrarily (409)
    assert client.post(
        f"/api/v1/shipments/{ship_id}/exceptions/{exc_id}/resolve",
        headers={"Authorization": f"Bearer {s_tok}"},
        json={"status": "OPEN", "resolution_notes": "Reopen"},
    ).status_code == 409
