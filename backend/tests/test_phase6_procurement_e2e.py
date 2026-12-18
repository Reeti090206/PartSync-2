from collections.abc import Generator
from datetime import datetime, timedelta, timezone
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
def e2e_env() -> Generator[dict[str, object], None, None]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
        dbapi_conn.create_function("AsBinary", 1, lambda x: x)
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda x: x)
        dbapi_conn.create_function("ST_AsEWKB", 1, lambda x: x)

    for model in (Organization, User, Part, Inventory):
        @event.listens_for(model, "before_insert")
        def _ts(_m, _c, t):
            now = datetime.now(timezone.utc)
            for col in ("created_at", "updated_at", "last_verified_at"):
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
        alpha = Organization(
            id=uuid4(), name="Factory Alpha MIHAN", org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED, address="MIHAN SEZ Sector 2",
            city="Nagpur", state="Maharashtra", country="India",
            latitude=21.0595, longitude=79.0480, location="POINT(79.0480 21.0595)",
            contact_email="proc@alpha.example", is_discoverable=False, is_synthetic=True,
        )
        beta = Organization(
            id=uuid4(), name="Factory Beta Hingna", org_type=OrgType.FACTORY,
            verification_status=VerificationStatus.VERIFIED, address="Hingna MIDC Plot 9",
            city="Nagpur", state="Maharashtra", country="India",
            latitude=21.1190, longitude=78.9950, location="POINT(78.9950 21.1190)",
            contact_email="sales@beta.example", is_discoverable=True, is_synthetic=True,
        )
        butibori = Organization(
            id=uuid4(), name="Industrial Supplies Butibori", org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED, address="Butibori MIDC Block B",
            city="Nagpur", state="Maharashtra", country="India",
            latitude=20.9200, longitude=79.0050, location="POINT(79.0050 20.9200)",
            contact_email="orders@butibori.example", is_discoverable=True,
            hide_exact_coordinates=True, is_synthetic=True,
        )

        alpha_u = User(id=uuid4(), organization_id=alpha.id, email="alpha@example.com", password_hash="x", full_name="Alpha Buyer", role=UserRole.ORG_ADMIN)
        beta_u = User(id=uuid4(), organization_id=beta.id, email="beta@example.com", password_hash="x", full_name="Beta Seller", role=UserRole.ORG_ADMIN)
        buti_u = User(id=uuid4(), organization_id=butibori.id, email="buti@example.com", password_hash="x", full_name="Butibori Seller", role=UserRole.ORG_ADMIN)

        p_2rs = Part(
            id=uuid4(), canonical_part_number="6205-2RS", name="Deep Groove Ball Bearing 6205-2RS",
            category="Bearings", manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "2RS", "unit": "pcs"},
            is_synthetic=True,
        )
        p_zz = Part(
            id=uuid4(), canonical_part_number="6205-ZZ", name="Deep Groove Ball Bearing 6205-ZZ",
            category="Bearings", manufacturer="SKF",
            specs={"bore_diameter_mm": 25, "outer_diameter_mm": 52, "width_mm": 15, "seal_type": "ZZ", "unit": "pcs"},
            is_synthetic=True,
        )
        db.add_all([alpha, beta, butibori, alpha_u, beta_u, buti_u, p_2rs, p_zz])
        db.flush()

        inv_beta_2rs = Inventory(
            id=uuid4(), organization_id=beta.id, part_id=p_2rs.id,
            original_name="SKF 6205-2RS Surplus", available_quantity=5, reserved_quantity=2,
            unit_price=Decimal("420.00"), currency="INR", warehouse_location="PRIVATE-BAY-1",
            condition=PartCondition.SURPLUS_UNUSED, verification_status=InventoryVerificationStatus.VERIFIED,
            is_synthetic=True,
        )
        inv_buti_2rs = Inventory(
            id=uuid4(), organization_id=butibori.id, part_id=p_2rs.id,
            original_name="SKF 6205-2RS Sealed", available_quantity=8, reserved_quantity=0,
            unit_price=Decimal("395.00"), currency="INR", warehouse_location="PRIVATE-RACK-4",
            condition=PartCondition.NEW, verification_status=InventoryVerificationStatus.VERIFIED,
            is_synthetic=True,
        )
        inv_beta_zz = Inventory(
            id=uuid4(), organization_id=beta.id, part_id=p_zz.id,
            original_name="SKF 6205-ZZ Shielded", available_quantity=6, reserved_quantity=0,
            unit_price=Decimal("360.00"), currency="INR",
            condition=PartCondition.NEW, verification_status=InventoryVerificationStatus.VERIFIED,
            is_synthetic=True,
        )
        db.add_all([inv_beta_2rs, inv_buti_2rs, inv_beta_zz])
        db.commit()

        env_data = {
            "session_local": SessionLocal,
            "beta_id": str(beta.id),
            "butibori_id": str(butibori.id),
            "p_2rs_id": str(p_2rs.id),
            "inv_beta_id": str(inv_beta_2rs.id),
            "inv_buti_id": str(inv_buti_2rs.id),
            "alpha_token": create_access_token(alpha_u.id, alpha.id, UserRole.ORG_ADMIN.value),
            "beta_token": create_access_token(beta_u.id, beta.id, UserRole.ORG_ADMIN.value),
            "buti_token": create_access_token(buti_u.id, butibori.id, UserRole.ORG_ADMIN.value),
        }

    with TestClient(app) as client:
        yield {"client": client, **env_data}

    app.dependency_overrides.clear()
    engine.dispose()


def test_nagpur_6205_end_to_end_discovery_rfq_quote_compare_po_notifications(e2e_env: dict[str, object]) -> None:
    client = cast(TestClient, e2e_env["client"])
    alpha_tok = cast(str, e2e_env["alpha_token"])
    beta_tok = cast(str, e2e_env["beta_token"])
    buti_tok = cast(str, e2e_env["buti_token"])

    # Step 1: Discover nearby verified suppliers for 6205-2RS (MIHAN Nagpur -> Hingna & Butibori)
    stock_resp = client.post(
        "/api/v1/suppliers/stock-discovery",
        headers={"Authorization": f"Bearer {alpha_tok}"},
        json={"query": "6205-2RS", "radius_km": 50, "sort_by": "recommended"},
    )
    assert stock_resp.status_code == 200, stock_resp.text
    offers = stock_resp.json()["items"]
    exact_offers = [o for o in offers if o["part"]["canonical_part_number"] == "6205-2RS"]
    assert len(exact_offers) == 2
    # Privacy & free stock checks
    for o in exact_offers:
        assert "reserved_quantity" not in o
        assert "warehouse_location" not in o
        assert "address" not in o["supplier"]
        assert o["ranking_explanation"]["is_probability"] is False

    buti_offer = next(o for o in exact_offers if o["supplier"]["name"] == "Industrial Supplies Butibori")
    beta_offer = next(o for o in exact_offers if o["supplier"]["name"] == "Factory Beta Hingna")
    assert buti_offer["free_quantity"] == 8
    assert buti_offer["supplier"]["coordinates_hidden"] is True
    assert buti_offer["supplier"]["latitude"] is None
    assert beta_offer["free_quantity"] == 3

    # Step 2: Factory Alpha sends multi-supplier RFQ for 4 units
    rfq_resp = client.post(
        "/api/v1/rfqs",
        headers={"Authorization": f"Bearer {alpha_tok}"},
        json={
            "part_id": e2e_env["p_2rs_id"],
            "required_quantity": 4,
            "unit": "pcs",
            "urgency": "HIGH",
            "targets": [
                {"supplier_organization_id": e2e_env["beta_id"], "source_inventory_id": e2e_env["inv_beta_id"]},
                {"supplier_organization_id": e2e_env["butibori_id"], "source_inventory_id": e2e_env["inv_buti_id"]},
            ],
            "send_immediately": True,
        },
    )
    assert rfq_resp.status_code == 201
    rfq_id = rfq_resp.json()["id"]

    # Both suppliers received notifications
    assert client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {buti_tok}"}).json()["unread_count"] == 1
    assert client.get("/api/v1/notifications", headers={"Authorization": f"Bearer {beta_tok}"}).json()["unread_count"] == 1

    # Step 3: Both suppliers submit quotations; Butibori revises once (v1 -> v2)
    future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    q_beta = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {beta_tok}"},
        json={"source_inventory_id": e2e_env["inv_beta_id"], "unit_price": "420.00", "currency": "INR", "offered_quantity": 3, "lead_time_days": 1, "valid_until": future},
    ).json()
    q_buti_v1 = client.post(
        f"/api/v1/rfqs/{rfq_id}/quotations",
        headers={"Authorization": f"Bearer {buti_tok}"},
        json={"source_inventory_id": e2e_env["inv_buti_id"], "unit_price": "400.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 2, "valid_until": future},
    ).json()
    q_buti_v2 = client.put(
        f"/api/v1/quotations/{q_buti_v1['id']}",
        headers={"Authorization": f"Bearer {buti_tok}"},
        json={"source_inventory_id": e2e_env["inv_buti_id"], "unit_price": "390.00", "currency": "INR", "offered_quantity": 4, "lead_time_days": 1, "valid_until": future},
    ).json()
    assert q_buti_v2["current_version"] == 2

    # Inventory remains completely untouched before acceptance/PO
    SessionLocal = e2e_env["session_local"]
    with SessionLocal() as db:  # type: ignore[operator]
        inv_b = db.get(Inventory, UUID(cast(str, e2e_env["inv_buti_id"])))
        assert inv_b is not None and inv_b.available_quantity == 8 and inv_b.reserved_quantity == 0

    # Step 4: Buyer compares quotations & selects Butibori (meets qty=4 & faster/lower INR)
    cmp_resp = client.get(f"/api/v1/rfqs/{rfq_id}/compare", headers={"Authorization": f"Bearer {alpha_tok}"}).json()
    assert cmp_resp["currency_mismatch"] is False
    assert cmp_resp["recommended_quotation_id"] == q_buti_v2["id"]

    sel_resp = client.post(
        f"/api/v1/rfqs/{rfq_id}/select-quotation",
        headers={"Authorization": f"Bearer {alpha_tok}"},
        json={"quotation_id": q_buti_v2["id"]},
    ).json()
    assert sel_resp["selected_quotation"]["status"] == "ACCEPTED"
    assert sel_resp["rejected_quotation_ids"] == [q_beta["id"]]

    # Step 5: Buyer creates PO & executes full fulfillment lifecycle
    po_resp = client.post(
        "/api/v1/purchase-orders",
        headers={"Authorization": f"Bearer {alpha_tok}"},
        json={"quotation_id": q_buti_v2["id"], "submit_immediately": True, "idempotency_key": "nagpur-e2e-po"},
    ).json()
    po_id = po_resp["id"]
    assert po_resp["status"] == "SUBMITTED"
    assert Decimal(str(po_resp["total_amount"])) == Decimal("1560.00")

    for actor_tok, target_status, extra in [
        (buti_tok, "ACKNOWLEDGED", {}),
        (buti_tok, "PROCESSING", {}),
        (buti_tok, "SHIPPED", {"carrier_name": "Nagpur Industrial Logistics", "shipping_reference": "NIL-2026-01"}),
        (alpha_tok, "DELIVERED", {}),
        (alpha_tok, "COMPLETED", {}),
    ]:
        tr = client.post(
            f"/api/v1/purchase-orders/{po_id}/transition",
            headers={"Authorization": f"Bearer {actor_tok}"},
            json={"target_status": target_status, **extra},
        )
        assert tr.status_code == 200, tr.text
        assert tr.json()["status"] == target_status

    timeline = client.get(f"/api/v1/purchase-orders/{po_id}/timeline", headers={"Authorization": f"Bearer {alpha_tok}"}).json()
    assert len(timeline) >= 9
    assert timeline[-1]["event_type"] == "PO_COMPLETED"
