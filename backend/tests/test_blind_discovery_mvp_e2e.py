"""End-to-end MVP test for Blind Inventory Discovery (Factory Alpha, Beta, Gamma)."""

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
from app.db.enums import (
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    UserRole,
    VerificationStatus,
)
from app.db.models import (
    BlindDiscoveryMatch,
    BlindOffer,
    BlindRequest,
    Inventory,
    InventoryFulfilmentMovement,
    InventoryImport,
    Notification,
    Organization,
    Part,
    PartAlias,
    PurchaseOrder,
    PurchaseOrderItem,
    Quotation,
    RFQ,
    RFQTarget,
    Shipment,
    ShipmentItem,
    User,
)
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


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _setup_sqlite(dbapi_conn: object, _rec: object) -> None:
        dbapi_conn.create_function("ST_GeogFromText", 1, lambda v: v)  # type: ignore[attr-defined]
        dbapi_conn.create_function("AsBinary", 1, lambda v: v)  # type: ignore[attr-defined]
        cur = dbapi_conn.cursor()  # type: ignore[attr-defined]
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    for model in (
        Organization,
        User,
        Part,
        PartAlias,
        InventoryImport,
        Inventory,
        RFQ,
        RFQTarget,
        Quotation,
        PurchaseOrder,
        PurchaseOrderItem,
        Shipment,
        ShipmentItem,
        InventoryFulfilmentMovement,
        Notification,
        BlindDiscoveryMatch,
        BlindRequest,
        BlindOffer,
    ):
        tbl = cast(Table, model.__table__)
        for col in tbl.columns:
            if col.computed is not None:
                col.computed = None
        for idx in list(tbl.indexes):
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
                tbl.indexes.discard(idx)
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


def _create_org_user(
    db: Session,
    *,
    name: str,
    email: str,
    lat: float,
    lon: float,
    blind_enabled: bool,
    org_type: OrgType = OrgType.FACTORY,
) -> tuple[Organization, User, dict[str, str]]:
    org = Organization(
        name=name,
        org_type=org_type,
        verification_status=VerificationStatus.VERIFIED,
        address=f"Secret Warehouse {name}",
        city="Nagpur",
        state="Maharashtra",
        country="India",
        latitude=lat,
        longitude=lon,
        location=f"POINT({lon} {lat})",
        contact_email=f"secret@{email.split('@')[1]}",
        contact_phone="+91-9999999999",
        blind_discovery_enabled=blind_enabled,
        blind_allow_exact_match=True,
        blind_allow_potential_match=True,
        blind_min_order_quantity=1,
        blind_permitted_categories=[],
    )
    db.add(org)
    db.flush()

    user = User(
        organization_id=org.id,
        email=email,
        password_hash="hashed",
        full_name=f"Owner {name}",
        role=UserRole.ORG_ADMIN,
    )
    db.add(user)
    db.commit()
    db.refresh(org)
    db.refresh(user)
    tok = create_access_token(user_id=user.id, organization_id=org.id, role=user.role.value)
    return org, user, {"Authorization": f"Bearer {tok}"}


def test_full_blind_discovery_happy_path_alpha_beta_gamma(
    client: TestClient, db_session: Session
) -> None:
    alpha, _ua, h_alpha = _create_org_user(
        db_session, name="Factory Alpha", email="a@alpha.example.com", lat=21.05, lon=79.04, blind_enabled=False
    )
    beta, _ub, h_beta = _create_org_user(
        db_session, name="Factory Beta", email="b@beta.example.com", lat=21.10, lon=78.98, blind_enabled=True
    )
    gamma, _ug, h_gamma = _create_org_user(
        db_session, name="Factory Gamma", email="g@gamma.example.com", lat=20.93, lon=79.01, blind_enabled=False
    )

    part = Part(
        canonical_part_number="6205-2RS",
        name="SKF 6205-2RS Deep Groove Ball Bearing",
        category="Bearings",
        manufacturer="SKF",
        specs={"bore_mm": 25.0, "od_mm": 52.0, "width_mm": 15.0, "seal_type": "2RS"},
    )
    db_session.add(part)
    db_session.flush()

    inv_beta = Inventory(
        organization_id=beta.id,
        part_id=part.id,
        original_part_number="BETA-INTERNAL-SKU-999",
        original_name="Secret Beta Stock",
        condition=PartCondition.SURPLUS_UNUSED,
        available_quantity=6,
        reserved_quantity=0,
        warehouse_location="AISLE-Z9",
        verification_status=InventoryVerificationStatus.VERIFIED,
    )
    inv_gamma = Inventory(
        organization_id=gamma.id,
        part_id=part.id,
        original_part_number="GAMMA-SKU-888",
        original_name="Gamma Stock (Disabled)",
        condition=PartCondition.NEW,
        available_quantity=10,
        reserved_quantity=0,
        verification_status=InventoryVerificationStatus.VERIFIED,
    )
    db_session.add_all([inv_beta, inv_gamma])
    db_session.commit()

    # 2-3. Alpha searches anonymously -> discovers Beta ONLY (Gamma is disabled)
    r_search = client.post(
        "/api/v1/blind-discovery/search",
        headers=h_alpha,
        json={"query": "6205-2RS", "required_quantity": 4},
    )
    assert r_search.status_code == 200
    items = r_search.json()["items"]
    assert len(items) == 1
    found = items[0]
    raw_search_text = r_search.text
    # Strictly assert zero identity / SKU / exact qty / coords / contact leakage
    for forbidden in [
        "Factory Beta",
        str(beta.id),
        str(inv_beta.id),
        "BETA-INTERNAL-SKU-999",
        "AISLE-Z9",
        "Secret Warehouse",
        "secret@beta.example.com",
        "+91-9999999999",
        "21.1",
        "78.98",
        "available_quantity",
        "free_quantity",
    ]:
        assert forbidden not in raw_search_text, f"Privacy leak detected: {forbidden}"
    assert found["anon_supplier_ref"].startswith("SUP-")
    assert found["availability_band"] == "MEDIUM"
    assert found["distance_band"] == "< 10 km"

    # 4. Alpha sends anonymous request to Beta's opaque ref
    r_req = client.post(
        "/api/v1/blind-discovery/requests",
        headers=h_alpha,
        json={
            "anon_supplier_ref": found["anon_supplier_ref"],
            "required_quantity": 4,
            "delivery_requirements": "MIHAN Gate 2 urgent delivery",
        },
    )
    assert r_req.status_code == 201
    req_data = r_req.json()
    req_id = req_data["id"]
    assert req_data["disclosure_status"] == "HIDDEN"
    assert req_data["disclosed_partner"] is None
    assert "Factory Beta" not in r_req.text

    # Gamma cannot see Beta's request
    assert client.get(f"/api/v1/blind-discovery/requests/{req_id}", headers=h_gamma).status_code == 403

    # 5. Beta sees request anonymously (cannot see Factory Alpha) and submits an offer
    r_inc = client.get("/api/v1/blind-discovery/requests?role=SUPPLIER", headers=h_beta)
    assert r_inc.status_code == 200
    assert len(r_inc.json()["items"]) == 1
    assert "Factory Alpha" not in r_inc.text
    assert str(alpha.id) not in r_inc.text

    r_offer = client.post(
        f"/api/v1/blind-discovery/requests/{req_id}/offers",
        headers=h_beta,
        json={
            "offered_quantity": 4,
            "unit_price": "415.00",
            "currency": "INR",
            "condition": "SURPLUS_UNUSED",
            "delivery_estimate": "Same day pickup",
            "notes": "Unused factory spare",
        },
    )
    assert r_offer.status_code == 201
    offer_id = r_offer.json()["offers"][0]["id"]
    assert r_offer.json()["disclosed_partner"] is None

    # 6. Alpha requests identity disclosure
    r_dreq = client.post(f"/api/v1/blind-discovery/requests/{req_id}/disclosure/request", headers=h_alpha)
    assert r_dreq.status_code == 200
    assert r_dreq.json()["disclosure_status"] == "PENDING"
    assert r_dreq.json()["disclosed_partner"] is None

    # 7-8. Beta approves -> one-sided approval MUST STILL keep identities hidden!
    r_b_app = client.post(f"/api/v1/blind-discovery/requests/{req_id}/disclosure/approve", headers=h_beta)
    assert r_b_app.status_code == 200
    assert r_b_app.json()["disclosure_status"] == "PENDING"
    assert r_b_app.json()["supplier_disclosure_approved"] is True
    assert r_b_app.json()["buyer_disclosure_approved"] is False
    assert r_b_app.json()["disclosed_partner"] is None
    assert "Factory Alpha" not in r_b_app.text
    assert "Factory Beta" not in client.get(f"/api/v1/blind-discovery/requests/{req_id}", headers=h_alpha).text

    # 9-10. Alpha approves -> NOW both parties see each other's approved identity
    r_a_app = client.post(f"/api/v1/blind-discovery/requests/{req_id}/disclosure/approve", headers=h_alpha)
    assert r_a_app.status_code == 200
    assert r_a_app.json()["disclosure_status"] == "DISCLOSED"
    assert r_a_app.json()["disclosed_partner"]["name"] == "Factory Beta"

    r_b_view = client.get(f"/api/v1/blind-discovery/requests/{req_id}", headers=h_beta)
    assert r_b_view.status_code == 200
    assert r_b_view.json()["disclosed_partner"]["name"] == "Factory Alpha"

    # 11-12. Alpha accepts Beta's offer -> atomic reservation + PO + movement ledger
    r_acc = client.post(f"/api/v1/blind-discovery/offers/{offer_id}/accept", headers=h_alpha)
    assert r_acc.status_code == 200
    acc_data = r_acc.json()
    assert acc_data["reserved_quantity"] == 4
    assert acc_data["po_number"].startswith("PO-BLD-")

    db_session.expire_all()
    inv_after = db_session.get(Inventory, UUID(str(inv_beta.id)))
    assert inv_after is not None
    assert inv_after.available_quantity == 6
    assert inv_after.reserved_quantity == 4
    assert inv_after.free_quantity == 2

    # Confirm PurchaseOrder and InventoryFulfilmentMovement exist
    po = db_session.get(PurchaseOrder, UUID(str(acc_data["purchase_order_id"])))
    assert po is not None
    assert po.buyer_organization_id == alpha.id
    assert po.supplier_organization_id == beta.id
    assert db_session.query(InventoryFulfilmentMovement).filter_by(inventory_id=inv_beta.id).count() == 1


def test_disclosure_rejection_keeps_identities_hidden_and_insufficient_stock_blocked(
    client: TestClient, db_session: Session
) -> None:
    _alpha, _ua, h_alpha = _create_org_user(
        db_session, name="Factory Alpha2", email="a2@alpha2.example.com", lat=21.05, lon=79.04, blind_enabled=False
    )
    beta, _ub, h_beta = _create_org_user(
        db_session, name="Factory Beta2", email="b2@beta2.example.com", lat=21.10, lon=78.98, blind_enabled=True
    )

    part = Part(
        canonical_part_number="6206-2RS",
        name="SKF 6206-2RS Bearing",
        category="Bearings",
        manufacturer="SKF",
        specs={"bore_mm": 30.0, "od_mm": 62.0, "width_mm": 16.0},
    )
    db_session.add(part)
    db_session.flush()

    inv = Inventory(
        organization_id=beta.id,
        part_id=part.id,
        original_part_number="B2-SKU",
        original_name="B2 Bearing",
        condition=PartCondition.NEW,
        available_quantity=2,
        reserved_quantity=0,
        verification_status=InventoryVerificationStatus.VERIFIED,
    )
    db_session.add(inv)
    db_session.commit()

    ref = client.post(
        "/api/v1/blind-discovery/search",
        headers=h_alpha,
        json={"query": "6206-2RS", "required_quantity": 2},
    ).json()["items"][0]["anon_supplier_ref"]

    req_id = client.post(
        "/api/v1/blind-discovery/requests",
        headers=h_alpha,
        json={"anon_supplier_ref": ref, "required_quantity": 2},
    ).json()["id"]

    # Request disclosure -> Beta rejects -> identities remain hidden
    client.post(f"/api/v1/blind-discovery/requests/{req_id}/disclosure/request", headers=h_alpha)
    r_rej = client.post(f"/api/v1/blind-discovery/requests/{req_id}/disclosure/reject", headers=h_beta)
    assert r_rej.status_code == 200
    assert r_rej.json()["disclosure_status"] == "REJECTED"
    assert r_rej.json()["disclosed_partner"] is None
    assert "Factory Beta2" not in r_rej.text
    assert "Factory Alpha2" not in r_rej.text

    # Over-stock offer cannot be accepted (3 > 2 available)
    r_off = client.post(
        f"/api/v1/blind-discovery/requests/{req_id}/offers",
        headers=h_beta,
        json={"offered_quantity": 3, "unit_price": "500.00", "condition": "NEW", "delivery_estimate": "2 days"},
    )
    offer_id = r_off.json()["offers"][0]["id"]
    r_acc = client.post(f"/api/v1/blind-discovery/offers/{offer_id}/accept", headers=h_alpha)
    assert r_acc.status_code == 409
    db_session.expire_all()
    assert db_session.get(Inventory, UUID(str(inv.id))).reserved_quantity == 0  # type: ignore[union-attr]
