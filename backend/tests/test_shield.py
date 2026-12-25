from collections.abc import Generator
from datetime import datetime, timezone
from decimal import Decimal
from typing import cast
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import (
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    ShieldAvailabilityBand,
    ShieldConsentStatus,
    ShieldIntroductionStatus,
    ShieldMatchType,
    UserRole,
    VerificationStatus,
)
from app.db.models import Base
from app.db.session import get_db
from app.main import app
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part, PartAlias
from app.modules.organizations.models import Organization
from app.modules.procurement.models import Notification
from app.modules.shield.models import ShieldMatch, ShieldRequest
from app.modules.shield.service import build_supplier_request_response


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
def shield_env() -> Generator[dict[str, object], None, None]:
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

    for model in (
        Organization,
        User,
        Part,
        PartAlias,
        Inventory,
        Notification,
        ShieldRequest,
        ShieldMatch,
    ):
        @event.listens_for(model, "before_insert")
        def _set_ts(_mapper: object, _conn: object, target: object) -> None:
            now = datetime.now(timezone.utc)
            if hasattr(target, "created_at") and getattr(target, "created_at") is None:
                setattr(target, "created_at", now)
            if hasattr(target, "updated_at") and getattr(target, "updated_at") is None:
                setattr(target, "updated_at", now)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db: Session = TestingSessionLocal()

    def _override_get_db() -> Generator[Session, None, None]:
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = _override_get_db

    factory_a = Organization(
        id=uuid4(),
        name="Alpha Precision Works",
        org_type=OrgType.FACTORY,
        verification_status=VerificationStatus.VERIFIED,
        address="Plot A-14, MIHAN SEZ",
        city="Nagpur",
        state="Maharashtra",
        country="India",
        latitude=21.057,
        longitude=79.048,
        location="POINT(79.048 21.057)",
        contact_email="buyer@alpha-secret.example.com",
        contact_phone="+91-9000011111",
    )
    factory_b = Organization(
        id=uuid4(),
        name="Beta Rival Manufacturing",
        org_type=OrgType.FACTORY,
        verification_status=VerificationStatus.VERIFIED,
        address="Plot B-99, Hingna MIDC",
        city="Nagpur",
        state="Maharashtra",
        country="India",
        latitude=21.112,
        longitude=78.981,
        location="POINT(78.981 21.112)",
        contact_email="ops@beta-rival.example.com",
        contact_phone="+91-9000022222",
    )
    db.add_all([factory_a, factory_b])
    db.flush()

    user_a = User(
        id=uuid4(),
        organization_id=factory_a.id,
        email="buyer@alpha-secret.example.com",
        password_hash="x",
        full_name="Alpha Buyer",
        role=UserRole.ORG_ADMIN,
        is_active=True,
    )
    user_b = User(
        id=uuid4(),
        organization_id=factory_b.id,
        email="ops@beta-rival.example.com",
        password_hash="x",
        full_name="Beta Ops",
        role=UserRole.ORG_ADMIN,
        is_active=True,
    )
    db.add_all([user_a, user_b])

    part_exact = Part(
        id=uuid4(),
        canonical_part_number="6205-2RS",
        name="Deep Groove Ball Bearing 6205-2RS",
        category="Bearings",
        manufacturer="SKF",
        description="25x52x15mm sealed ball bearing",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15},
    )
    part_alt = Part(
        id=uuid4(),
        canonical_part_number="6205-ZZ",
        name="Deep Groove Ball Bearing 6205-ZZ",
        category="Bearings",
        manufacturer="SKF",
        description="25x52x15mm shielded ball bearing",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15},
    )
    db.add_all([part_exact, part_alt])
    db.flush()

    inv_b_exact = Inventory(
        id=uuid4(),
        organization_id=factory_b.id,
        part_id=part_exact.id,
        original_part_number="6205-2RS",
        original_name="SKF Bearing 6205-2RS",
        condition=PartCondition.NEW,
        available_quantity=12,
        reserved_quantity=2,
        unit_price=Decimal("450.00"),
        currency="INR",
        warehouse_location="Rack B7-Secret",
        verification_status=InventoryVerificationStatus.VERIFIED,
        last_verified_at=datetime.now(timezone.utc),
    )
    inv_b_alt = Inventory(
        id=uuid4(),
        organization_id=factory_b.id,
        part_id=part_alt.id,
        original_part_number="6205-ZZ",
        original_name="SKF Bearing 6205-ZZ",
        condition=PartCondition.NEW,
        available_quantity=5,
        reserved_quantity=0,
        unit_price=Decimal("420.00"),
        currency="INR",
        warehouse_location="Rack B8-Secret",
        verification_status=InventoryVerificationStatus.VERIFIED,
        last_verified_at=datetime.now(timezone.utc),
    )
    db.add_all([inv_b_exact, inv_b_alt])
    db.commit()

    token_a = create_access_token(
        user_id=user_a.id,
        organization_id=factory_a.id,
        role=user_a.role.value,
    )
    token_b = create_access_token(
        user_id=user_b.id,
        organization_id=factory_b.id,
        role=user_b.role.value,
    )

    try:
        yield {
            "client": TestClient(app),
            "db": db,
            "factory_a": factory_a,
            "factory_b": factory_b,
            "user_a": user_a,
            "user_b": user_b,
            "part_exact": part_exact,
            "part_alt": part_alt,
            "inv_b_exact": inv_b_exact,
            "inv_b_alt": inv_b_alt,
            "headers_a": {"Authorization": f"Bearer {token_a}"},
            "headers_b": {"Authorization": f"Bearer {token_b}"},
        }
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def test_phase2_factory_a_cannot_access_factory_b_private_inventory(shield_env: dict[str, object]) -> None:
    client = cast(TestClient, shield_env["client"])
    inv_b = cast(Inventory, shield_env["inv_b_exact"])
    headers_a = cast(dict[str, str], shield_env["headers_a"])

    # Factory A's own inventory list must not include Factory B's items
    res_list = client.get("/api/v1/inventory", headers=headers_a)
    assert res_list.status_code == 200
    assert res_list.json()["total"] == 0

    # Factory A cannot read, update, or delete Factory B's inventory item
    assert client.get(f"/api/v1/inventory/{inv_b.id}", headers=headers_a).status_code == 403
    assert (
        client.patch(
            f"/api/v1/inventory/{inv_b.id}",
            json={"available_quantity": 99},
            headers=headers_a,
        ).status_code
        == 403
    )
    assert client.delete(f"/api/v1/inventory/{inv_b.id}", headers=headers_a).status_code == 403


def test_phase2_shield_responses_hide_identity_stock_and_location(shield_env: dict[str, object]) -> None:
    client = cast(TestClient, shield_env["client"])
    db = cast(Session, shield_env["db"])
    factory_a = cast(Organization, shield_env["factory_a"])
    factory_b = cast(Organization, shield_env["factory_b"])
    user_a = cast(User, shield_env["user_a"])
    part_exact = cast(Part, shield_env["part_exact"])
    inv_b = cast(Inventory, shield_env["inv_b_exact"])
    headers_a = cast(dict[str, str], shield_env["headers_a"])
    headers_b = cast(dict[str, str], shield_env["headers_b"])

    req = ShieldRequest(
        id=uuid4(),
        buyer_org_id=factory_a.id,
        created_by_user_id=user_a.id,
        requested_part_number="6205-2RS",
        normalized_part_number="6205-2RS",
        part_name="Deep Groove Ball Bearing 6205-2RS",
        requested_quantity=4,
    )
    db.add(req)
    db.flush()

    match = ShieldMatch(
        id=uuid4(),
        shield_request_id=req.id,
        supplier_org_id=factory_b.id,
        inventory_id=inv_b.id,
        part_id=part_exact.id,
        match_type=ShieldMatchType.EXACT_PART_NUMBER,
        availability_band=ShieldAvailabilityBand.SUFFICIENT,
        condition=PartCondition.NEW,
        region_label="Nagpur, Maharashtra",
        anonymous_label="Verified Partner #B1",
        introduction_status=ShieldIntroductionStatus.DISCOVERED,
        buyer_consent=ShieldConsentStatus.PENDING,
        supplier_consent=ShieldConsentStatus.PENDING,
    )
    db.add(match)
    db.commit()

    # Factory B cannot access Factory A's Shield request directly
    assert client.get(f"/api/v1/shield/requests/{req.id}", headers=headers_b).status_code == 403

    # Factory A sees restricted buyer-facing response with zero sensitive leaks
    res = client.get(f"/api/v1/shield/requests/{req.id}", headers=headers_a)
    assert res.status_code == 200
    body_text = res.text
    assert "Beta Rival Manufacturing" not in body_text
    assert "Plot B-99" not in body_text
    assert "Rack B7-Secret" not in body_text
    assert "ops@beta-rival.example.com" not in body_text
    assert str(factory_b.id) not in body_text
    assert str(inv_b.id) not in body_text

    data = res.json()
    m = data["matches"][0]
    assert m["availability_band"] == "SUFFICIENT"
    assert m["region_label"] == "Nagpur, Maharashtra"
    assert m["mutual_approval"] is False
    assert m["revealed_contact"] is None
    assert "available_quantity" not in m
    assert "free_quantity" not in m
    assert "unit_price" not in m

    # Supplier-facing serializer also hides Factory A's identity before mutual approval
    sup_view = build_supplier_request_response(match)
    sup_json = sup_view.model_dump_json()
    assert "Alpha Precision Works" not in sup_json
    assert "Plot A-14" not in sup_json
    assert "buyer@alpha-secret.example.com" not in sup_json
    assert str(factory_a.id) not in sup_json
    assert sup_view.mutual_approval is False
    assert sup_view.revealed_contact is None


def test_phase3_anonymous_matching_exact_normalized_partial_and_none(shield_env: dict[str, object]) -> None:
    client = cast(TestClient, shield_env["client"])
    headers_a = cast(dict[str, str], shield_env["headers_a"])

    # 1. Exact part number + potential alternative (qty=8: 6205-2RS has 10 free -> SUFFICIENT, 6205-ZZ has 5 free -> PARTIAL)
    res_exact = client.post(
        "/api/v1/shield/requests",
        json={
            "part_number": "6205-2RS",
            "part_name": "Deep Groove Ball Bearing 6205-2RS",
            "requested_quantity": 8,
            "urgency": "HIGH",
        },
        headers=headers_a,
    )
    assert res_exact.status_code == 201
    assert "Beta Rival Manufacturing" not in res_exact.text
    assert "Rack B7-Secret" not in res_exact.text
    data_exact = res_exact.json()
    assert len(data_exact["matches"]) == 2
    assert data_exact["matches"][0]["match_type"] == "EXACT_PART_NUMBER"
    assert data_exact["matches"][0]["availability_band"] == "SUFFICIENT"
    assert data_exact["matches"][1]["match_type"] == "POTENTIAL_ALTERNATIVE"
    assert data_exact["matches"][1]["availability_band"] == "PARTIAL"

    # 2. Normalized part number ("6205 2rs" -> "6205-2RS")
    res_norm = client.post(
        "/api/v1/shield/requests",
        json={
            "part_number": "6205 2rs",
            "part_name": "Ball Bearing",
            "requested_quantity": 4,
        },
        headers=headers_a,
    )
    assert res_norm.status_code == 201
    data_norm = res_norm.json()
    assert data_norm["normalized_part_number"] == "6205-2RS"
    assert data_norm["matches"][0]["match_type"] == "NORMALIZED_PART_NUMBER"
    assert data_norm["matches"][0]["availability_band"] == "SUFFICIENT"

    # 3. No matching part
    res_none = client.post(
        "/api/v1/shield/requests",
        json={
            "part_number": "XYZ-UNKNOWN-9999",
            "part_name": "Quantum Flux Capacitor",
            "requested_quantity": 2,
        },
        headers=headers_a,
    )
    assert res_none.status_code == 201
    assert res_none.json()["matches"] == []


def test_phase4_supplier_request_workflow_accept_and_reject(shield_env: dict[str, object]) -> None:
    client = cast(TestClient, shield_env["client"])
    headers_a = cast(dict[str, str], shield_env["headers_a"])
    headers_b = cast(dict[str, str], shield_env["headers_b"])

    # Buyer creates request -> 2 matches (exact + alt)
    res_create = client.post(
        "/api/v1/shield/requests",
        json={
            "part_number": "6205-2RS",
            "part_name": "Deep Groove Ball Bearing 6205-2RS",
            "requested_quantity": 4,
        },
        headers=headers_a,
    )
    assert res_create.status_code == 201
    matches = res_create.json()["matches"]
    match_exact_id = matches[0]["id"]
    match_alt_id = matches[1]["id"]

    # Before buyer requests intro, supplier sees 0 incoming requests
    assert client.get("/api/v1/shield/incoming", headers=headers_b).json()["total"] == 0

    # Factory B cannot trigger request-introduction on Factory A's match
    assert (
        client.post(
            f"/api/v1/shield/matches/{match_exact_id}/request-introduction",
            headers=headers_b,
        ).status_code
        == 403
    )

    # Buyer requests introduction on both matches
    r1 = client.post(
        f"/api/v1/shield/matches/{match_exact_id}/request-introduction",
        json={"note": "Need urgent replacement for line 2."},
        headers=headers_a,
    )
    assert r1.status_code == 200
    assert r1.json()["introduction_status"] == "INTRO_REQUESTED"

    r2 = client.post(
        f"/api/v1/shield/matches/{match_alt_id}/request-introduction",
        headers=headers_a,
    )
    assert r2.status_code == 200

    # Supplier sees 2 incoming requests, with buyer identity hidden
    inc = client.get("/api/v1/shield/incoming", headers=headers_b)
    assert inc.status_code == 200
    assert inc.json()["total"] == 2
    assert "Alpha Precision Works" not in inc.text
    assert "buyer@alpha-secret.example.com" not in inc.text

    # Factory A cannot accept/reject on behalf of Factory B
    assert client.post(f"/api/v1/shield/incoming/{match_exact_id}/accept", headers=headers_a).status_code == 403

    # Supplier accepts exact match -> SUPPLIER_ACCEPTED (identity still hidden)
    acc = client.post(
        f"/api/v1/shield/incoming/{match_exact_id}/accept",
        json={"note": "We can supply this."},
        headers=headers_b,
    )
    assert acc.status_code == 200
    assert acc.json()["introduction_status"] == "SUPPLIER_ACCEPTED"
    assert acc.json()["mutual_approval"] is False
    assert acc.json()["revealed_contact"] is None

    # Supplier rejects alt match -> SUPPLIER_REJECTED
    rej = client.post(
        f"/api/v1/shield/incoming/{match_alt_id}/reject",
        json={"note": "Keeping alt stock for internal maintenance."},
        headers=headers_b,
    )
    assert rej.status_code == 200
    assert rej.json()["introduction_status"] == "SUPPLIER_REJECTED"


def test_phase5_mutual_consent_all_combinations(shield_env: dict[str, object]) -> None:
    client = cast(TestClient, shield_env["client"])
    headers_a = cast(dict[str, str], shield_env["headers_a"])
    headers_b = cast(dict[str, str], shield_env["headers_b"])

    # Helper to create a request, request intro on both matches, and have supplier accept both
    req_res = client.post(
        "/api/v1/shield/requests",
        json={
            "part_number": "6205-2RS",
            "part_name": "Deep Groove Ball Bearing 6205-2RS",
            "requested_quantity": 2,
        },
        headers=headers_a,
    )
    assert req_res.status_code == 201
    m1_id = req_res.json()["matches"][0]["id"]
    m2_id = req_res.json()["matches"][1]["id"]

    for mid in (m1_id, m2_id):
        assert client.post(f"/api/v1/shield/matches/{mid}/request-introduction", headers=headers_a).status_code == 200
        assert client.post(f"/api/v1/shield/incoming/{mid}/accept", headers=headers_b).status_code == 200

    # Cross-org consent must be blocked (403)
    assert client.post(f"/api/v1/shield/matches/{m1_id}/buyer-consent", json={"approved": True}, headers=headers_b).status_code == 403
    assert client.post(f"/api/v1/shield/incoming/{m1_id}/supplier-consent", json={"approved": True}, headers=headers_a).status_code == 403

    # Case 1: Only buyer approves -> identity MUST stay hidden
    b_only = client.post(
        f"/api/v1/shield/matches/{m1_id}/buyer-consent",
        json={"approved": True},
        headers=headers_a,
    )
    assert b_only.status_code == 200
    assert b_only.json()["buyer_consent"] == "APPROVED"
    assert b_only.json()["supplier_consent"] == "PENDING"
    assert b_only.json()["mutual_approval"] is False
    assert b_only.json()["revealed_contact"] is None
    assert "Beta Rival Manufacturing" not in b_only.text

    # Case 2: Supplier declines after buyer approved -> DECLINED, identity stays hidden
    s_dec = client.post(
        f"/api/v1/shield/incoming/{m1_id}/supplier-consent",
        json={"approved": False, "note": "Competitor policy restriction."},
        headers=headers_b,
    )
    assert s_dec.status_code == 200
    assert s_dec.json()["introduction_status"] == "DECLINED"
    assert s_dec.json()["mutual_approval"] is False
    assert s_dec.json()["revealed_contact"] is None
    assert "Alpha Precision Works" not in s_dec.text

    # Case 3: Only supplier approves -> identity MUST stay hidden
    s_only = client.post(
        f"/api/v1/shield/incoming/{m2_id}/supplier-consent",
        json={"approved": True},
        headers=headers_b,
    )
    assert s_only.status_code == 200
    assert s_only.json()["mutual_approval"] is False
    assert s_only.json()["revealed_contact"] is None
    assert "Alpha Precision Works" not in s_only.text

    # Case 4: Buyer also approves -> MUTUALLY_APPROVED, both see contact info
    b_both = client.post(
        f"/api/v1/shield/matches/{m2_id}/buyer-consent",
        json={"approved": True},
        headers=headers_a,
    )
    assert b_both.status_code == 200
    b_data = b_both.json()
    assert b_data["introduction_status"] == "MUTUALLY_APPROVED"
    assert b_data["mutual_approval"] is True
    assert b_data["revealed_contact"]["organization_name"] == "Beta Rival Manufacturing"
    assert b_data["revealed_contact"]["contact_email"] == "ops@beta-rival.example.com"

    # Supplier now also sees buyer's revealed contact
    inc_final = client.get("/api/v1/shield/incoming", headers=headers_b).json()
    m2_sup = next(item for item in inc_final["items"] if item["match_id"] == m2_id)
    assert m2_sup["mutual_approval"] is True
    assert m2_sup["revealed_contact"]["organization_name"] == "Alpha Precision Works"
    assert m2_sup["revealed_contact"]["contact_email"] == "buyer@alpha-secret.example.com"

    # Case 5: Buyer declines on a new request
    req2 = client.post(
        "/api/v1/shield/requests",
        json={"part_number": "6205-2RS", "part_name": "Bearing", "requested_quantity": 1},
        headers=headers_a,
    ).json()
    m3_id = req2["matches"][0]["id"]
    client.post(f"/api/v1/shield/matches/{m3_id}/request-introduction", headers=headers_a)
    client.post(f"/api/v1/shield/incoming/{m3_id}/accept", headers=headers_b)
    b_dec = client.post(
        f"/api/v1/shield/matches/{m3_id}/buyer-consent",
        json={"approved": False},
        headers=headers_a,
    )
    assert b_dec.status_code == 200
    assert b_dec.json()["introduction_status"] == "DECLINED"
    assert b_dec.json()["revealed_contact"] is None



