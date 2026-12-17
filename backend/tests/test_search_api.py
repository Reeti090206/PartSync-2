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
def search_api_env() -> Generator[dict[str, object], None, None]:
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

    alpha_id, beta_id, supplier_id, pending_org_id = uuid4(), uuid4(), uuid4(), uuid4()
    alpha_user_id, pending_user_id = uuid4(), uuid4()
    p_2rs_id, p_zz_id, p_6206_id, p_ambig1_id, p_ambig2_id, p_zero_id = (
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
                    name="Factory Alpha",
                    org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_ALPHA_ADDR",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.0583,
                    longitude=79.0485,
                    location="POINT(79.0485 21.0583)",
                    contact_email="alpha@example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=beta_id,
                    name="Factory Beta",
                    org_type=OrgType.FACTORY,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_BETA_ADDR",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.1165,
                    longitude=78.9901,
                    location="POINT(78.9901 21.1165)",
                    contact_email="beta@example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=supplier_id,
                    name="Industrial Supplies",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.VERIFIED,
                    address="PRIVATE_SUPPLIER_ADDR",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=20.9312,
                    longitude=78.9951,
                    location="POINT(78.9951 20.9312)",
                    contact_email="supplier@example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=pending_org_id,
                    name="Pending Supplier",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.PENDING,
                    address="PRIVATE_PENDING_ADDR",
                    city="Nagpur",
                    state="Maharashtra",
                    country="India",
                    latitude=21.14,
                    longitude=79.08,
                    location="POINT(79.08 21.14)",
                    contact_email="pending@example.com",
                    is_synthetic=True,
                ),
            ]
        )

        db.add_all(
            [
                User(
                    id=alpha_user_id,
                    organization_id=alpha_id,
                    full_name="Alpha Engineer",
                    email="eng@alpha.example.com",
                    password_hash="hashed",
                    role=UserRole.ORG_USER,
                    is_active=True,
                ),
                User(
                    id=pending_user_id,
                    organization_id=pending_org_id,
                    full_name="Pending User",
                    email="user@pending.example.com",
                    password_hash="hashed",
                    role=UserRole.ORG_USER,
                    is_active=True,
                ),
            ]
        )

        db.add_all(
            [
                Part(
                    id=p_2rs_id,
                    canonical_part_number="6205-2RS",
                    name="Deep Groove Ball Bearing 6205-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="Deep groove ball bearing 25x52x15 rubber seal",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "2RS"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_zz_id,
                    canonical_part_number="6205-ZZ",
                    name="Deep Groove Ball Bearing 6205-ZZ",
                    category="Bearings",
                    manufacturer="FAG",
                    description="Deep groove ball bearing 25x52x15 metal shield",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "ZZ"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_6206_id,
                    canonical_part_number="6206-2RS",
                    name="Deep Groove Ball Bearing 6206-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="Deep groove ball bearing 30x62x16 rubber seal",
                    specs={"bore_mm": 30, "od_mm": 62, "width_mm": 16, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "2RS"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_ambig1_id,
                    canonical_part_number="AB-100",
                    name="Coupling Element AB-100",
                    category="Couplings",
                    manufacturer="KTR",
                    specs={},
                    is_synthetic=True,
                ),
                Part(
                    id=p_ambig2_id,
                    canonical_part_number="AB 100",
                    name="Coupling Element AB 100",
                    category="Couplings",
                    manufacturer="KTR",
                    specs={},
                    is_synthetic=True,
                ),
                Part(
                    id=p_zero_id,
                    canonical_part_number="LC1D09",
                    name="Contactor 24V Coil LC1D09",
                    category="Electrical",
                    manufacturer="Schneider Electric",
                    description="Industrial contactor with pending/flagged stock only",
                    specs={"voltage_v": 24, "poles": 3},
                    is_synthetic=True,
                ),
            ]
        )

        db.add(
            PartAlias(
                id=uuid4(),
                part_id=p_2rs_id,
                alias_part_number="6205 DDU",
                alias_description="NSK 2RS equivalent",
                source_type=AliasSourceType.IMPORT,
            )
        )

        db.add_all(
            [
                Inventory(
                    id=uuid4(),
                    organization_id=beta_id,
                    part_id=p_2rs_id,
                    original_name="Beta 6205-2RS",
                    available_quantity=5,
                    reserved_quantity=2,
                    unit_price=Decimal("410.00"),
                    warehouse_location="PRIVATE_RACK_BETA",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=2),
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_zz_id,
                    original_name="Supplier 6205-ZZ",
                    available_quantity=8,
                    reserved_quantity=0,
                    unit_price=Decimal("375.00"),
                    warehouse_location="PRIVATE_RACK_SUPPLIER",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=alpha_id,
                    part_id=p_6206_id,
                    original_name="Alpha Own 6206-2RS",
                    available_quantity=4,
                    reserved_quantity=0,
                    warehouse_location="PRIVATE_RACK_ALPHA",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                # Pending org & flagged stock must never surface in verified search
                Inventory(
                    id=uuid4(),
                    organization_id=pending_org_id,
                    part_id=p_zero_id,
                    original_name="Pending Contactor",
                    available_quantity=10,
                    reserved_quantity=0,
                    warehouse_location="PRIVATE_RACK_PENDING",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_zero_id,
                    original_name="Flagged Contactor",
                    available_quantity=3,
                    reserved_quantity=0,
                    warehouse_location="PRIVATE_RACK_FLAGGED",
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
    alpha_token = create_access_token(
        user_id=alpha_user_id,
        organization_id=alpha_id,
        role=UserRole.ORG_USER.value,
    )
    client = TestClient(app)

    yield {
        "client": client,
        "alpha_headers": {"Authorization": f"Bearer {alpha_token}"},
        "alpha_id": alpha_id,
        "beta_id": beta_id,
        "p_2rs_id": p_2rs_id,
        "p_zz_id": p_zz_id,
        "p_6206_id": p_6206_id,
    }
    app.dependency_overrides.clear()


def test_search_endpoints_require_authentication(search_api_env: dict[str, object]) -> None:
    client = cast(TestClient, search_api_env["client"])

    for method, path, kwargs in (
        ("POST", "/api/search/parts", {"json": {"query": "6205-2RS"}}),
        ("POST", "/api/v1/search/parts", {"json": {"query": "6205-2RS"}}),
        ("GET", "/api/search/parts?q=6205-2RS", {}),
        ("GET", "/api/v1/search/exact?part_number=6205-2RS", {}),
        ("POST", "/api/search/compare", {"json": {"target_part_id": str(uuid4()), "candidate_part_ids": [str(uuid4())]}}),
    ):
        resp = client.request(method, path, **kwargs)
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    bad_resp = client.get(
        "/api/search/parts?q=6205",
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert bad_resp.status_code == 401


def test_general_search_both_prefixes_explainability_and_no_private_leaks(
    search_api_env: dict[str, object],
) -> None:
    client = cast(TestClient, search_api_env["client"])
    headers = cast(dict[str, str], search_api_env["alpha_headers"])

    post_resp = client.post(
        "/api/search/parts",
        headers=headers,
        json={"query": "6205-2RS"},
    )
    v1_get_resp = client.get(
        "/api/v1/search/parts?q=6205-2RS",
        headers=headers,
    )
    assert post_resp.status_code == 200
    assert v1_get_resp.status_code == 200

    body = post_resp.json()
    assert body == v1_get_resp.json()
    assert body["exact_match_found"] is True
    top = body["items"][0]
    assert top["part"]["canonical_part_number"] == "6205-2RS"
    assert top["match_tier"] == "CANONICAL_PART_NUMBER"
    assert top["compatibility_classification"] == "EXACT"
    assert top["is_valid_alternative"] is True
    assert top["ranking_explanation"]["is_probability"] is False
    assert "not a probability" in top["ranking_explanation"]["score_note"].lower()
    assert top["dimensions"]["distance_km"] is None
    assert top["dimensions"]["delivery_estimate"] is None
    assert top["total_free_quantity"] == 3  # 5 available - 2 reserved

    serialized = str(body)
    for secret in ("PRIVATE_BETA_ADDR", "PRIVATE_RACK_BETA", "beta@example.com", "PRIVATE_PENDING_ADDR"):
        assert secret not in serialized


def test_exact_endpoint_filters_and_ambiguous_results(search_api_env: dict[str, object]) -> None:
    client = cast(TestClient, search_api_env["client"])
    headers = cast(dict[str, str], search_api_env["alpha_headers"])

    alias_resp = client.get(
        "/api/search/exact?part_number=6205+DDU",
        headers=headers,
    )
    assert alias_resp.status_code == 200
    alias_data = alias_resp.json()
    assert alias_data["match_type"] == "REGISTERED_ALIAS"
    assert alias_data["matches"][0]["part"]["canonical_part_number"] == "6205-2RS"

    ambig_resp = client.get(
        "/api/v1/search/exact?part_number=AB-100",
        headers=headers,
    )
    assert ambig_resp.status_code == 200
    ambig_data = ambig_resp.json()
    assert ambig_data["match_type"] == "AMBIGUOUS"
    assert ambig_data["is_ambiguous"] is True
    assert len(ambig_data["matches"]) == 2


def test_manufacturer_pagination_validation_and_stock_filters(
    search_api_env: dict[str, object],
) -> None:
    client = cast(TestClient, search_api_env["client"])
    headers = cast(dict[str, str], search_api_env["alpha_headers"])

    # Manufacturer filtering
    mfg_resp = client.post(
        "/api/v1/search/parts",
        headers=headers,
        json={"query": "ball bearing", "manufacturer": "FAG"},
    )
    assert mfg_resp.status_code == 200
    assert mfg_resp.json()["total"] == 1
    assert mfg_resp.json()["items"][0]["part"]["canonical_part_number"] == "6205-ZZ"

    # Pagination across 3 bearings
    p1 = client.get("/api/search/parts?q=ball+bearing&page=1&page_size=2", headers=headers).json()
    p2 = client.get("/api/search/parts?q=ball+bearing&page=2&page_size=2", headers=headers).json()
    assert p1["total"] == 3
    assert len(p1["items"]) == 2
    assert len(p2["items"]) == 1

    # Validation limits & spoofed org_id protection
    assert client.get("/api/search/parts?q=bearing&page=0", headers=headers).status_code == 422
    assert client.get("/api/search/parts?q=bearing&page_size=101", headers=headers).status_code == 422
    assert (
        client.post(
            "/api/search/parts",
            headers=headers,
            json={"query": "bearing", "organization_id": str(uuid4())},
        ).status_code
        == 422
    )

    # Pending org / flagged inventory results show 0 visible stock and vanish with in_stock_only=true
    zero_res = client.post("/api/search/parts", headers=headers, json={"query": "Schneider Electric"}).json()
    assert zero_res["total"] == 1
    assert zero_res["items"][0]["total_free_quantity"] == 0
    stocked_res = client.post(
        "/api/search/parts",
        headers=headers,
        json={"query": "Schneider Electric", "in_stock_only": True},
    ).json()
    assert stocked_res["total"] == 0

    # Empty query returns cleanly
    empty_res = client.post("/api/search/parts", headers=headers, json={"query": "   "}).json()
    assert empty_res["total"] == 0
    assert empty_res["items"] == []


def test_target_compatibility_incompatible_exclusion_and_compare_endpoint(
    search_api_env: dict[str, object],
) -> None:
    client = cast(TestClient, search_api_env["client"])
    headers = cast(dict[str, str], search_api_env["alpha_headers"])
    p_2rs_id = cast(UUID, search_api_env["p_2rs_id"])
    p_zz_id = cast(UUID, search_api_env["p_zz_id"])
    p_6206_id = cast(UUID, search_api_env["p_6206_id"])

    # Search with inline target_specs: 6206-2RS (30mm) is INCOMPATIBLE and excluded when flag set
    all_resp = client.post(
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
            "exclude_incompatible": False,
        },
    )
    assert all_resp.status_code == 200
    items = all_resp.json()["items"]
    by_pn = {item["part"]["canonical_part_number"]: item for item in items}
    assert by_pn["6205-2RS"]["compatibility_classification"] == "EXACT"
    assert by_pn["6205-ZZ"]["compatibility_classification"] == "POTENTIAL_ALTERNATIVE"
    assert by_pn["6206-2RS"]["compatibility_classification"] == "INCOMPATIBLE"
    assert by_pn["6206-2RS"]["is_valid_alternative"] is False
    assert by_pn["6206-2RS"]["inventory_listings"][0]["is_own_organization"] is True
    assert by_pn["6205-2RS"]["inventory_listings"][0]["is_own_organization"] is False
    assert items[-1]["part"]["canonical_part_number"] == "6206-2RS"

    excl_resp = client.post(
        "/api/search/parts",
        headers=headers,
        json={
            "query": "ball bearing",
            "target_part_id": str(p_2rs_id),
            "exclude_incompatible": True,
        },
    )
    assert excl_resp.status_code == 200
    excl_pns = [i["part"]["canonical_part_number"] for i in excl_resp.json()["items"]]
    assert "6206-2RS" not in excl_pns
    assert "6205-2RS" in excl_pns
    assert "6205-ZZ" in excl_pns

    # Missing target_part_id returns standardized 404 AppException
    missing_resp = client.post(
        "/api/search/parts",
        headers=headers,
        json={"query": "bearing", "target_part_id": str(uuid4())},
    )
    assert missing_resp.status_code == 404
    assert missing_resp.json()["error"]["code"] == "TARGET_PART_NOT_FOUND"

    # Dedicated compare endpoint
    cmp_resp = client.post(
        "/api/v1/search/compare",
        headers=headers,
        json={
            "target_part_id": str(p_2rs_id),
            "candidate_part_ids": [str(p_zz_id), str(p_6206_id)],
        },
    )
    assert cmp_resp.status_code == 200
    cmp_body = cmp_resp.json()
    assert cmp_body["target_part"]["canonical_part_number"] == "6205-2RS"
    assert cmp_body["comparisons"][0]["compatibility"]["classification"] == "POTENTIAL_ALTERNATIVE"
    assert cmp_body["comparisons"][1]["compatibility"]["classification"] == "INCOMPATIBLE"
