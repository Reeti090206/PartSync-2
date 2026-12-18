from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.db.enums import (
    AliasSourceType,
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    UserRole,
    VerificationStatus,
)
from app.db.models import Base, Inventory, Organization, Part, PartAlias, User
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
def e2e_search_env() -> Generator[dict[str, object], None, None]:
    """Synthetic end-to-end Phase 4 test environment modeled on Nagpur industrial hub."""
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

    @event.listens_for(PartAlias, "before_insert")
    def _set_alias_ts(_mapper: object, _conn: object, target: PartAlias) -> None:
        target.created_at = target.created_at or datetime.now(timezone.utc)

    _prepare_sqlite_tables()
    Base.metadata.create_all(bind=engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    alpha_id, beta_id, butibori_id, unverified_id = uuid4(), uuid4(), uuid4(), uuid4()
    alpha_user_id, unverified_user_id = uuid4(), uuid4()
    p_6205_2rs, p_6205_zz, p_6206_2rs, p_bolt_fine, p_bolt_coarse, p_generic = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        db.add_all(
            [
                Organization(
                    id=alpha_id,
                    name="Factory Alpha MIHAN",
                    org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_MIHAN_PLOT_12",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.0583,
                    longitude=79.0485,
                    location="POINT(79.0485 21.0583)",
                    contact_email="alpha-mihan@example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=beta_id,
                    name="Factory Beta Hingna",
                    org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_HINGNA_SHED_4",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.1165,
                    longitude=78.9901,
                    location="POINT(78.9901 21.1165)",
                    contact_email="beta-hingna@example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=butibori_id,
                    name="Butibori Industrial Supplies",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_BUTIBORI_DEPOT",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=20.9312,
                    longitude=78.9951,
                    location="POINT(78.9951 20.9312)",
                    contact_email="sales@butibori.example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=unverified_id,
                    name="Unverified Depot",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.PENDING,
                    address="PRIVATE_PENDING_DEPOT",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.15,
                    longitude=79.09,
                    location="POINT(79.09 21.15)",
                    contact_email="pending@depot.example.com",
                    is_synthetic=True,
                ),
            ]
        )

        db.add_all(
            [
                User(
                    id=alpha_user_id,
                    organization_id=alpha_id,
                    full_name="Maintenance Lead",
                    email="lead@alpha.example.com",
                    password_hash="hashed",
                    role=UserRole.ORG_USER,
                    is_active=True,
                ),
                User(
                    id=unverified_user_id,
                    organization_id=unverified_id,
                    full_name="Pending User",
                    email="pending@depot.example.com",
                    password_hash="hashed",
                    role=UserRole.ORG_USER,
                    is_active=True,
                ),
            ]
        )

        db.add_all(
            [
                Part(
                    id=p_6205_2rs,
                    canonical_part_number="6205-2RS",
                    name="Deep Groove Ball Bearing 6205-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="Single row radial ball bearing 25x52x15 double rubber seal",
                    specs={
                        "bore": "2.5 cm",
                        "od_mm": 52,
                        "width_mm": 15,
                        "bearing_type": "DEEP_GROOVE_BALL",
                        "seal_type": "2RS",
                    },
                    is_synthetic=True,
                ),
                Part(
                    id=p_6205_zz,
                    canonical_part_number="6205-ZZ",
                    name="Deep Groove Ball Bearing 6205-ZZ",
                    category="Bearings",
                    manufacturer="FAG",
                    description="Single row radial ball bearing 25x52x15 metal shielded",
                    specs={
                        "bore_mm": 25,
                        "od_mm": 52,
                        "width_mm": 15,
                        "bearing_type": "DEEP_GROOVE_BALL",
                        "seal_type": "ZZ",
                    },
                    is_synthetic=True,
                ),
                Part(
                    id=p_6206_2rs,
                    canonical_part_number="6206-2RS",
                    name="Deep Groove Ball Bearing 6206-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="Single row radial ball bearing 30x62x16 double rubber seal",
                    specs={
                        "bore_mm": 30,
                        "od_mm": 62,
                        "width_mm": 16,
                        "bearing_type": "DEEP_GROOVE_BALL",
                        "seal_type": "2RS",
                    },
                    is_synthetic=True,
                ),
                Part(
                    id=p_bolt_fine,
                    canonical_part_number="HEX-M12-15",
                    name="Hex Bolt M12x1.5 Stainless 304",
                    category="Fasteners",
                    manufacturer="Unbrako",
                    description="M12x1.5 SS304 hex cap bolt length 40mm",
                    specs={},
                    is_synthetic=True,
                ),
                Part(
                    id=p_bolt_coarse,
                    canonical_part_number="HEX-M12-175",
                    name="Hex Bolt M12x1.75 Carbon Steel",
                    category="Fasteners",
                    manufacturer="Unbrako",
                    description="M12x1.75 carbon steel hex cap bolt length 40mm",
                    specs={},
                    is_synthetic=True,
                ),
                Part(
                    id=p_generic,
                    canonical_part_number="GEN-BRG-01",
                    name="Industrial Ball Bearing Housing",
                    category="Bearings",
                    manufacturer=None,
                    description="General purpose bearing housing assembly without dimensions",
                    specs={},
                    is_synthetic=True,
                ),
            ]
        )

        db.add_all(
            [
                PartAlias(
                    id=uuid4(),
                    part_id=p_6205_2rs,
                    alias_part_number="6205 DDU",
                    alias_description="NSK contact rubber sealed cross reference",
                    source_type=AliasSourceType.IMPORT,
                ),
                PartAlias(
                    id=uuid4(),
                    part_id=p_6205_zz,
                    alias_part_number="6205-2Z",
                    alias_description="SKF metal shield designation",
                    source_type=AliasSourceType.MANUAL,
                ),
            ]
        )

        db.add_all(
            [
                Inventory(
                    id=uuid4(),
                    organization_id=beta_id,
                    part_id=p_6205_2rs,
                    original_name="Hingna 6205-2RS",
                    available_quantity=5,
                    reserved_quantity=2,  # 3 free
                    unit_price=Decimal("430.00"),
                    warehouse_location="HINGNA_BAY_A1",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=3),
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=butibori_id,
                    part_id=p_6205_2rs,
                    original_name="Butibori 6205-2RS",
                    available_quantity=8,
                    reserved_quantity=0,  # 8 free -> total 11 free across verified orgs
                    unit_price=Decimal("410.00"),
                    warehouse_location="BUTIBORI_SHELF_9",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=1),
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=butibori_id,
                    part_id=p_6205_zz,
                    original_name="Butibori 6205-ZZ",
                    available_quantity=12,
                    reserved_quantity=0,
                    unit_price=Decimal("360.00"),
                    warehouse_location="BUTIBORI_SHELF_10",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=beta_id,
                    part_id=p_6206_2rs,
                    original_name="Hingna 6206-2RS",
                    available_quantity=20,
                    reserved_quantity=0,
                    warehouse_location="HINGNA_BAY_B2",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                # Unverified org & flagged inventory must stay hidden even from own unverified user in network search
                Inventory(
                    id=uuid4(),
                    organization_id=unverified_id,
                    part_id=p_generic,
                    original_name="Pending Depot Bearing Housing",
                    available_quantity=50,
                    reserved_quantity=0,
                    warehouse_location="UNVERIFIED_RACK",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=butibori_id,
                    part_id=p_bolt_fine,
                    original_name="Flagged Bolt",
                    available_quantity=100,
                    reserved_quantity=0,
                    warehouse_location="FLAGGED_BIN",
                    verification_status=InventoryVerificationStatus.FLAGGED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
            ]
        )
        db.commit()

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    alpha_headers = {
        "Authorization": f"Bearer {create_access_token(user_id=alpha_user_id, organization_id=alpha_id, role=UserRole.ORG_USER.value)}"
    }
    unverified_headers = {
        "Authorization": f"Bearer {create_access_token(user_id=unverified_user_id, organization_id=unverified_id, role=UserRole.ORG_USER.value)}"
    }

    yield {
        "client": client,
        "alpha_headers": alpha_headers,
        "unverified_headers": unverified_headers,
        "p_6205_2rs": p_6205_2rs,
        "p_6205_zz": p_6205_zz,
        "p_6206_2rs": p_6206_2rs,
        "p_bolt_fine": p_bolt_fine,
        "p_bolt_coarse": p_bolt_coarse,
        "p_generic": p_generic,
    }
    app.dependency_overrides.clear()


def test_complete_phase4_industrial_search_journey_e2e(e2e_search_env: dict[str, object]) -> None:
    client = cast(TestClient, e2e_search_env["client"])
    headers = cast(dict[str, str], e2e_search_env["alpha_headers"])
    unverified_headers = cast(dict[str, str], e2e_search_env["unverified_headers"])
    p_6205_2rs = cast(UUID, e2e_search_env["p_6205_2rs"])
    p_6205_zz = cast(UUID, e2e_search_env["p_6205_zz"])
    p_6206_2rs = cast(UUID, e2e_search_env["p_6206_2rs"])
    p_bolt_fine = cast(UUID, e2e_search_env["p_bolt_fine"])
    p_bolt_coarse = cast(UUID, e2e_search_env["p_bolt_coarse"])

    # 1. Exact canonical lookup (with formatting normalization ' 6205 2rs ') -> total 3 + 8 = 11 free
    exact_res = client.get("/api/search/exact?part_number=%206205%202rs%20", headers=headers)
    assert exact_res.status_code == 200
    exact_json = exact_res.json()
    assert exact_json["match_type"] == "CANONICAL_PART_NUMBER"
    assert exact_json["matches"][0]["total_free_quantity"] == 11
    assert len(exact_json["matches"][0]["inventory_listings"]) == 2

    # 2. Alias & manufacturer-qualified lookup via exact endpoint
    alias_res = client.get("/api/v1/search/exact?part_number=6205+DDU", headers=headers)
    assert alias_res.status_code == 200
    assert alias_res.json()["match_type"] == "REGISTERED_ALIAS"
    assert alias_res.json()["matches"][0]["part"]["canonical_part_number"] == "6205-2RS"

    mfg_res = client.get("/api/search/exact?part_number=SKF-6205-2RS&manufacturer=SKF", headers=headers)
    assert mfg_res.status_code == 200
    assert mfg_res.json()["match_type"] == "MANUFACTURER_QUALIFIED"
    assert mfg_res.json()["matches"][0]["part"]["canonical_part_number"] == "6205-2RS"

    # 3. Hybrid search with misspelled query (fuzzy): must NEVER mark fuzzy as EXACT
    fuzzy_res = client.post("/api/v1/search/parts", headers=headers, json={"query": "radal ball beering"})
    assert fuzzy_res.status_code == 200
    fuzzy_body = fuzzy_res.json()
    assert fuzzy_body["exact_match_found"] is False
    assert fuzzy_body["total"] >= 1
    assert all(i["match_tier"] == "FUZZY" for i in fuzzy_body["items"])

    # 4. Hybrid search with inline target specs + ranking & safety verification:
    #    6205-2RS (stored as 2.5 cm -> 25 mm) -> EXACT (ranked first!)
    #    6205-ZZ -> POTENTIAL_ALTERNATIVE (requires engineering validation)
    #    GEN-BRG-01 -> RELATED (missing dimensions)
    #    6206-2RS (30x62x16, 20 fresh units) -> INCOMPATIBLE (demoted last, is_valid_alternative=False)
    ranked_res = client.post(
        "/api/search/parts",
        headers=headers,
        json={
            "query": "ball bearing",
            "category": "Bearings",
            "target_specs": {
                "bore_mm": 25,
                "od_mm": 52,
                "width_mm": 15,
                "bearing_type": "DEEP_GROOVE_BALL",
                "seal_type": "2RS",
            },
            "page": 1,
            "page_size": 10,
        },
    )
    assert ranked_res.status_code == 200
    ranked_items = ranked_res.json()["items"]
    pns = [i["part"]["canonical_part_number"] for i in ranked_items]
    assert pns.index("6205-2RS") < pns.index("6205-ZZ") < pns.index("GEN-BRG-01") < pns.index("6206-2RS")

    by_pn = {i["part"]["canonical_part_number"]: i for i in ranked_items}
    assert by_pn["6205-2RS"]["compatibility_classification"] == "EXACT"
    assert by_pn["6205-2RS"]["requires_engineering_validation"] is False
    assert by_pn["6205-ZZ"]["compatibility_classification"] == "POTENTIAL_ALTERNATIVE"
    assert by_pn["6205-ZZ"]["requires_engineering_validation"] is True
    assert by_pn["6205-ZZ"]["is_valid_alternative"] is True
    assert by_pn["GEN-BRG-01"]["compatibility_classification"] == "RELATED"
    assert by_pn["6206-2RS"]["compatibility_classification"] == "INCOMPATIBLE"
    assert by_pn["6206-2RS"]["is_valid_alternative"] is False

    # 5. Compatibility comparison endpoint checks M12x1.5 vs M12x1.75 thread pitch conflict cleanly
    cmp_threads = client.post(
        "/api/search/compare",
        headers=headers,
        json={
            "target_part_id": str(p_bolt_fine),
            "candidate_part_ids": [str(p_bolt_coarse)],
        },
    )
    assert cmp_threads.status_code == 200
    thread_compat = cmp_threads.json()["comparisons"][0]["compatibility"]
    assert thread_compat["classification"] == "INCOMPATIBLE"
    assert any(c["attribute"] == "thread_pitch_mm" for c in thread_compat["conflicting_attributes"])

    # Also compare bearings directly via API
    cmp_bearings = client.post(
        "/api/v1/search/compare",
        headers=headers,
        json={
            "target_part_id": str(p_6205_2rs),
            "candidate_part_ids": [str(p_6205_zz), str(p_6206_2rs)],
        },
    )
    assert cmp_bearings.status_code == 200
    assert cmp_bearings.json()["comparisons"][0]["compatibility"]["classification"] == "POTENTIAL_ALTERNATIVE"
    assert cmp_bearings.json()["comparisons"][1]["compatibility"]["classification"] == "INCOMPATIBLE"

    # 6. Organization isolation & visibility: unverified depot & flagged bolts expose 0 verified stock
    pending_stock_check = client.get(
        "/api/search/parts?q=GEN-BRG-01",
        headers=unverified_headers,
    )
    assert pending_stock_check.status_code == 200
    assert pending_stock_check.json()["items"][0]["total_free_quantity"] == 0

    flagged_check = client.post(
        "/api/search/parts",
        headers=headers,
        json={"query": "HEX-M12-15"},
    )
    assert flagged_check.status_code == 200
    assert flagged_check.json()["items"][0]["total_free_quantity"] == 0

    # Ensure no private fields leak anywhere
    raw_dump = str(ranked_res.json()) + str(exact_json)
    for private_token in (
        "PRIVATE_MIHAN_PLOT_12",
        "PRIVATE_HINGNA_SHED_4",
        "PRIVATE_BUTIBORI_DEPOT",
        "PRIVATE_PENDING_DEPOT",
        "HINGNA_BAY_A1",
        "BUTIBORI_SHELF_9",
        "beta-hingna@example.com",
    ):
        assert private_token not in raw_dump
