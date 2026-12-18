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

from app.core.exceptions import AppException
from app.core.security import create_access_token
from app.db.enums import OrgType, ShipmentStatus, UserRole, VerificationStatus
from app.db.models import Base, Organization, Part, User
from app.db.session import get_db
from app.main import app
from app.modules.logistics.carriers import (
    get_carrier_adapter,
    validate_carrier_metadata,
    validate_tracking_reference,
)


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


def test_carrier_adapter_validation_and_offline_guard() -> None:
    assert validate_tracking_reference("BD-9988/A1") == "BD-9988/A1"
    with pytest.raises(AppException):
        validate_tracking_reference("bad tracking with spaces")
    with pytest.raises(AppException):
        validate_carrier_metadata({f"k{i}": i for i in range(26)})

    adapter = get_carrier_adapter("BLUEDART")
    assert adapter.supports_live_api is False
    ev = adapter.normalize_manual_update(
        shipment_status=ShipmentStatus.IN_TRANSIT,
        description="Arrived at Wardha Hub",
        location_text="Wardha, MH",
        event_timestamp=None,
        carrier_tracking_number="BD-5551",
    )
    assert ev.source == "CARRIER_MANUAL:BLUEDART"
    assert ev.raw_payload["carrier_tracking_number"] == "BD-5551"

    with pytest.raises(AppException) as exc:
        adapter.fetch_remote_tracking("BD-5551")
    assert exc.value.status_code == 501


def test_carrier_list_and_manual_tracking_event_idempotency() -> None:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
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
    try:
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
            b_u = User(id=uuid4(), organization_id=buyer.id, email="b@a.com", password_hash="x", full_name="B", role=UserRole.ORG_ADMIN)
            s_u = User(id=uuid4(), organization_id=sup.id, email="s@a.com", password_hash="x", full_name="S", role=UserRole.ORG_ADMIN)
            part = Part(id=uuid4(), canonical_part_number="6205-2RS", name="Bearing", category="Bearings")
            db.add_all([buyer, sup, b_u, s_u, part])
            db.commit()
            b_tok = create_access_token(b_u.id, buyer.id, UserRole.ORG_ADMIN.value)
            s_tok = create_access_token(s_u.id, sup.id, UserRole.ORG_ADMIN.value)
            sup_id, part_id = str(sup.id), str(part.id)

        with TestClient(app) as client:
            carriers = client.get("/api/v1/logistics/carriers", headers={"Authorization": f"Bearer {b_tok}"})
            assert carriers.status_code == 200
            assert any(c["carrier_code"] == "INTERNAL" and c["supports_live_api"] is False for c in carriers.json())

            po_id = client.post(
                "/api/v1/purchase-orders",
                headers={"Authorization": f"Bearer {b_tok}"},
                json={
                    "supplier_organization_id": sup_id,
                    "part_id": part_id,
                    "quantity": 5,
                    "unit_price": "400.00",
                    "submit_immediately": True,
                },
            ).json()["id"]
            client.post(f"/api/v1/purchase-orders/{po_id}/transition", headers={"Authorization": f"Bearer {s_tok}"}, json={"target_status": "ACKNOWLEDGED"})

            ship_id = client.post(
                "/api/v1/shipments",
                headers={"Authorization": f"Bearer {s_tok}"},
                json={
                    "purchase_order_id": po_id,
                    "items": [{"quantity": 5}],
                    "carrier_code": "BLUEDART",
                    "carrier_tracking_number": "BD-778899",
                    "dispatch_immediately": True,
                },
            ).json()["id"]

            # Buyer cannot add carrier update
            assert client.post(
                f"/api/v1/shipments/{ship_id}/tracking-events",
                headers={"Authorization": f"Bearer {b_tok}"},
                json={"description": "Unauthorized ping"},
            ).status_code == 403

            ev_payload = {
                "description": "Departed Nagpur Origin Hub",
                "location_text": "Nagpur Airport Hub",
                "idempotency_key": "trk-update-01",
            }
            r1 = client.post(f"/api/v1/shipments/{ship_id}/tracking-events", headers={"Authorization": f"Bearer {s_tok}"}, json=ev_payload)
            assert r1.status_code == 200
            assert len(r1.json()["tracking_events"]) == 3

            # Idempotent replay does NOT duplicate tracking event
            r2 = client.post(f"/api/v1/shipments/{ship_id}/tracking-events", headers={"Authorization": f"Bearer {s_tok}"}, json=ev_payload)
            assert r2.status_code == 200
            assert len(r2.json()["tracking_events"]) == 3
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
