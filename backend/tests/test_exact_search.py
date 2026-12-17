from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.enums import (
    AliasSourceType,
    InventoryVerificationStatus,
    OrgType,
    PartCondition,
    VerificationStatus,
)
from app.db.models import Base, Inventory, Organization, Part, PartAlias
from app.modules.search.schemas import ExactMatchType
from app.modules.search.service import find_exact_part_matches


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
def search_db() -> Generator[dict[str, object], None, None]:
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

    for model in (Organization, Part, Inventory):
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

    alpha_id, beta_id, supplier_id, pending_org_id, suspended_org_id = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    p_6205_2rs_id = uuid4()
    p_6205_2rs1_id = uuid4()
    p_6205_zz_id = uuid4()
    p_12_34_id = uuid4()
    p_123_4_id = uuid4()
    p_mfg_prefixed_id = uuid4()
    p_schneider_id = uuid4()
    p_abb_100_id = uuid4()
    p_no_inv_id = uuid4()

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
                    latitude=21.0583,
                    longitude=79.0485,
                    location="POINT(79.0485 21.0583)",
                    contact_email="private-alpha@example.com",
                    contact_phone="+91-712-1111111",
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
                    latitude=21.1165,
                    longitude=78.9901,
                    location="POINT(78.9901 21.1165)",
                    contact_email="private-beta@example.com",
                    contact_phone="+91-712-2222222",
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
                    latitude=20.9312,
                    longitude=78.9951,
                    location="POINT(78.9951 20.9312)",
                    contact_email="private-supplier@example.com",
                    contact_phone="+91-712-3333333",
                    is_synthetic=True,
                ),
                Organization(
                    id=pending_org_id,
                    name="Pending Dealer",
                    org_type=OrgType.SUPPLIER,
                    verification_status=VerificationStatus.PENDING,
                    address="PRIVATE_PENDING_ADDR",
                    city="Nagpur",
                    state="Maharashtra",
                    latitude=21.14,
                    longitude=79.08,
                    location="POINT(79.08 21.14)",
                    contact_email="private-pending@example.com",
                    is_synthetic=True,
                ),
                Organization(
                    id=suspended_org_id,
                    name="Suspended Spares",
                    org_type=OrgType.REPAIR_SHOP,
                    verification_status=VerificationStatus.SUSPENDED,
                    address="PRIVATE_SUSPENDED_ADDR",
                    city="Nagpur",
                    state="Maharashtra",
                    latitude=21.15,
                    longitude=79.09,
                    location="POINT(79.09 21.15)",
                    contact_email="private-suspended@example.com",
                    is_synthetic=True,
                ),
            ]
        )

        db.add_all(
            [
                Part(
                    id=p_6205_2rs_id,
                    canonical_part_number="6205-2RS",
                    name="Deep Groove Ball Bearing 6205-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="Single row deep groove ball bearing",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_6205_2rs1_id,
                    canonical_part_number="6205-2RS1",
                    name="Deep Groove Ball Bearing 6205-2RS1",
                    category="Bearings",
                    manufacturer="SKF",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS1"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_6205_zz_id,
                    canonical_part_number="6205-ZZ",
                    name="Deep Groove Ball Bearing 6205-ZZ",
                    category="Bearings",
                    manufacturer="FAG",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "ZZ"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_12_34_id,
                    canonical_part_number="12-34",
                    name="Coupling Pin 12-34",
                    category="Fasteners",
                    specs={},
                ),
                Part(
                    id=p_123_4_id,
                    canonical_part_number="123-4",
                    name="Coupling Pin 123-4",
                    category="Fasteners",
                    specs={},
                ),
                Part(
                    id=p_mfg_prefixed_id,
                    canonical_part_number="FAG-6308-2RSR",
                    name="Ball Bearing FAG 6308-2RSR",
                    category="Bearings",
                    manufacturer="FAG",
                    specs={},
                ),
                Part(
                    id=p_schneider_id,
                    canonical_part_number="LC1D09",
                    name="Contactor LC1D09",
                    category="Electrical",
                    manufacturer="Schneider Electric",
                    specs={},
                ),
                Part(
                    id=p_abb_100_id,
                    canonical_part_number="100",
                    name="Relay Module 100",
                    category="Electrical",
                    manufacturer="ABB",
                    specs={},
                ),
                Part(
                    id=p_no_inv_id,
                    canonical_part_number="M12X1.5",
                    name="Metric Plug M12x1.5",
                    category="Fittings",
                    manufacturer=None,
                    description=None,
                    specs={},
                ),
            ]
        )

        db.add_all(
            [
                PartAlias(
                    id=uuid4(),
                    part_id=p_6205_2rs_id,
                    alias_part_number="6205 2RS DDU",
                    alias_description="NSK equivalent alias",
                    source_type=AliasSourceType.IMPORT,
                ),
                PartAlias(
                    id=uuid4(),
                    part_id=p_6205_2rs1_id,
                    alias_part_number="6205_2RS1_SKF",
                    source_type=AliasSourceType.MANUAL,
                ),
                PartAlias(
                    id=uuid4(),
                    part_id=p_abb_100_id,
                    alias_part_number="ABB 100-REL",
                    source_type=AliasSourceType.SYSTEM,
                ),
            ]
        )

        db.add_all(
            [
                # Factory Beta: 5 available, 2 reserved => 3 free (VERIFIED org & VERIFIED inv)
                Inventory(
                    id=uuid4(),
                    organization_id=beta_id,
                    part_id=p_6205_2rs_id,
                    original_part_number="6205 2RS",
                    original_name="Ball Bearing 25mm ID Rubber Sealed",
                    condition=PartCondition.NEW,
                    available_quantity=5,
                    reserved_quantity=2,
                    unit_price=Decimal("420.00"),
                    currency="INR",
                    warehouse_location="PRIVATE_RACK_B04",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=2),
                    is_synthetic=True,
                ),
                # Industrial Supplies: TWO listings for 6205-2RS (NEW=8 free, SURPLUS_UNUSED=4 free)
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_6205_2rs_id,
                    original_part_number="SKF 6205-2RS",
                    original_name="6205-2RS Deep Groove Bearing",
                    condition=PartCondition.NEW,
                    available_quantity=8,
                    reserved_quantity=0,
                    unit_price=Decimal("395.00"),
                    currency="INR",
                    warehouse_location="PRIVATE_AISLE_1",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=1),
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_6205_2rs_id,
                    original_part_number="6205-2RS SURPLUS",
                    original_name="6205-2RS Surplus Lot",
                    condition=PartCondition.SURPLUS_UNUSED,
                    available_quantity=4,
                    reserved_quantity=0,
                    unit_price=None,
                    currency="INR",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=4),
                    is_synthetic=True,
                ),
                # Factory Beta: fully reserved (0 free) listing -> excluded when in_stock_only=True
                Inventory(
                    id=uuid4(),
                    organization_id=beta_id,
                    part_id=p_6205_2rs_id,
                    original_part_number="6205-2RS REFURB",
                    original_name="Refurbished 6205-2RS",
                    condition=PartCondition.REFURBISHED,
                    available_quantity=3,
                    reserved_quantity=3,
                    unit_price=Decimal("250.00"),
                    currency="INR",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                # Industrial Supplies: FLAGGED inventory -> MUST NOT be exposed to Factory Alpha
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_6205_2rs_id,
                    original_part_number="6205-2RS FLAGGED",
                    original_name="Flagged 6205-2RS",
                    condition=PartCondition.USED_TESTED,
                    available_quantity=10,
                    reserved_quantity=0,
                    verification_status=InventoryVerificationStatus.FLAGGED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                # Pending & Suspended orgs holding 6205-2RS -> MUST NOT be visible
                Inventory(
                    id=uuid4(),
                    organization_id=pending_org_id,
                    part_id=p_6205_2rs_id,
                    original_name="Pending Dealer Bearing",
                    available_quantity=20,
                    reserved_quantity=0,
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=suspended_org_id,
                    part_id=p_6205_2rs_id,
                    original_name="Suspended Shop Bearing",
                    available_quantity=15,
                    reserved_quantity=0,
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                # Factory Alpha's own PENDING inventory (tests own-org policy)
                Inventory(
                    id=uuid4(),
                    organization_id=alpha_id,
                    part_id=p_6205_2rs1_id,
                    original_name="Alpha Pending 6205-2RS1",
                    available_quantity=6,
                    reserved_quantity=1,
                    verification_status=InventoryVerificationStatus.PENDING,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
            ]
        )
        db.commit()

    yield {
        "SessionLocal": SessionLocal,
        "alpha_id": alpha_id,
        "beta_id": beta_id,
        "supplier_id": supplier_id,
        "pending_org_id": pending_org_id,
        "p_6205_2rs_id": p_6205_2rs_id,
        "p_6205_2rs1_id": p_6205_2rs1_id,
        "p_12_34_id": p_12_34_id,
        "p_mfg_prefixed_id": p_mfg_prefixed_id,
        "p_schneider_id": p_schneider_id,
        "p_no_inv_id": p_no_inv_id,
    }


def test_canonical_exact_matching_and_formatting_variations(search_db: dict[str, object]) -> None:
    SessionLocal = search_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = search_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        for query in ("6205-2RS", "6205-2rs", "  6205   2rs ", "6205_2RS", "6205/2RS", "6205\u20132rs"):
            res = find_exact_part_matches(db, query, caller_org_id=alpha_id)
            assert res.match_type == ExactMatchType.CANONICAL_PART_NUMBER
            assert res.is_ambiguous is False
            assert len(res.matches) == 1
            assert res.matches[0].part.canonical_part_number == "6205-2RS"
            # Factory Beta (3 free) + Industrial Supplies NEW (8) + SURPLUS_UNUSED (4) = 15
            assert res.matches[0].total_free_quantity == 15
            assert len(res.matches[0].inventory_listings) == 3

        # Partial/substring queries must NEVER match exact
        for non_exact in ("6205", "2RS", "6205-2R", "6205-2RS1-EXTRA", "62052RS", "Deep Groove"):
            res = find_exact_part_matches(db, non_exact, caller_org_id=alpha_id)
            if non_exact == "6205-2RS1":
                continue
            assert res.match_type == ExactMatchType.NONE, f"Unexpected match for {non_exact}"
            assert res.matches == []

        # Distinct separator boundaries remain distinct
        res_12_34 = find_exact_part_matches(db, "12-34", caller_org_id=alpha_id)
        assert res_12_34.match_type == ExactMatchType.CANONICAL_PART_NUMBER
        assert res_12_34.matches[0].part.canonical_part_number == "12-34"

        res_123_4 = find_exact_part_matches(db, "123-4", caller_org_id=alpha_id)
        assert res_123_4.match_type == ExactMatchType.CANONICAL_PART_NUMBER
        assert res_123_4.matches[0].part.canonical_part_number == "123-4"

        # Empty and invalid inputs handled safely
        for invalid in (None, "", "   ", "---", 6205, ["6205-2RS"]):
            res = find_exact_part_matches(db, invalid, caller_org_id=alpha_id)
            assert res.match_type == ExactMatchType.NONE
            assert res.matches == []


def test_alias_matching_and_no_auto_alias_creation(search_db: dict[str, object]) -> None:
    SessionLocal = search_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = search_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        initial_alias_count = len(db.execute(select(PartAlias)).scalars().all())

        res = find_exact_part_matches(db, "  6205-2rs-ddu ", caller_org_id=alpha_id)
        assert res.match_type == ExactMatchType.REGISTERED_ALIAS
        assert res.is_ambiguous is False
        assert len(res.matches) == 1
        assert res.matches[0].part.canonical_part_number == "6205-2RS"
        assert res.matches[0].matched_value == "6205 2RS DDU"
        assert "alias" in res.explanation.lower()

        res_2 = find_exact_part_matches(db, "6205/2RS1/SKF", caller_org_id=alpha_id)
        assert res_2.match_type == ExactMatchType.REGISTERED_ALIAS
        assert res_2.matches[0].part.canonical_part_number == "6205-2RS1"

        res_unknown = find_exact_part_matches(db, "UNKNOWN-ALIAS-999", caller_org_id=alpha_id)
        assert res_unknown.match_type == ExactMatchType.NONE

        # Search must never create or modify aliases automatically
        assert len(db.execute(select(PartAlias)).scalars().all()) == initial_alias_count


def test_ambiguous_normalized_matches_are_flagged_safely(search_db: dict[str, object]) -> None:
    SessionLocal = search_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = search_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # Two distinct canonical parts whose strings normalize identically ('7205-B' vs '7205 B')
        db.add_all(
            [
                Part(id=uuid4(), canonical_part_number="7205-B", name="Bearing 7205-B", category="Bearings", specs={}),
                Part(id=uuid4(), canonical_part_number="7205 B", name="Bearing 7205 B", category="Bearings", specs={}),
            ]
        )
        db.commit()

        res = find_exact_part_matches(db, "7205_b", caller_org_id=alpha_id)
        assert res.match_type == ExactMatchType.AMBIGUOUS
        assert res.is_ambiguous is True
        assert len(res.matches) == 2
        assert {m.part.canonical_part_number for m in res.matches} == {"7205-B", "7205 B"}


def test_manufacturer_qualified_matching_and_conflict_rejection(search_db: dict[str, object]) -> None:
    SessionLocal = search_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = search_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # Query includes OEM prefix matching Part.manufacturer ('SKF')
        res_skf = find_exact_part_matches(db, "SKF 6205-2RS", caller_org_id=alpha_id)
        assert res_skf.match_type == ExactMatchType.MANUFACTURER_QUALIFIED
        assert res_skf.matches[0].part.canonical_part_number == "6205-2RS"
        assert res_skf.matches[0].part.manufacturer == "SKF"

        # Multi-word OEM prefix ('Schneider Electric')
        res_schneider = find_exact_part_matches(db, "schneider electric lc1d09", caller_org_id=alpha_id)
        assert res_schneider.match_type == ExactMatchType.MANUFACTURER_QUALIFIED
        assert res_schneider.matches[0].part.canonical_part_number == "LC1D09"

        # Bare PN + explicit manufacturer matching DB prefixed canonical PN ('FAG-6308-2RSR')
        res_fag = find_exact_part_matches(db, "6308-2RSR", manufacturer="fag", caller_org_id=alpha_id)
        assert res_fag.match_type == ExactMatchType.MANUFACTURER_QUALIFIED
        assert res_fag.matches[0].part.canonical_part_number == "FAG-6308-2RSR"

        # Conflicting manufacturer must NEVER match even if numeric PN matches
        assert find_exact_part_matches(db, "FAG 6205-2RS", caller_org_id=alpha_id).match_type == ExactMatchType.NONE
        assert (
            find_exact_part_matches(db, "6205-2RS", manufacturer="FAG", caller_org_id=alpha_id).match_type
            == ExactMatchType.NONE
        )
        assert (
            find_exact_part_matches(db, "100", manufacturer="SKF", caller_org_id=alpha_id).match_type
            == ExactMatchType.NONE
        )
        # Explicit manufacturer match on ABB 100 succeeds
        res_abb = find_exact_part_matches(db, "100", manufacturer="ABB", caller_org_id=alpha_id)
        assert res_abb.match_type == ExactMatchType.CANONICAL_PART_NUMBER
        assert res_abb.matches[0].part.manufacturer == "ABB"


def test_inventory_visibility_isolation_and_public_fields(search_db: dict[str, object]) -> None:
    SessionLocal = search_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = search_db["alpha_id"]  # type: ignore[assignment]
    beta_id = search_db["beta_id"]  # type: ignore[assignment]
    pending_org_id = search_db["pending_org_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        res = find_exact_part_matches(db, "6205-2RS", caller_org_id=alpha_id, in_stock_only=True)
        listings = res.matches[0].inventory_listings

        # Only VERIFIED orgs with VERIFIED inventory and free_quantity > 0 appear
        org_ids = {item.organization.id for item in listings}
        assert pending_org_id not in org_ids
        assert all(item.verification_status == InventoryVerificationStatus.VERIFIED for item in listings)
        assert all(item.free_quantity > 0 for item in listings)

        # Free quantity does not double-subtract reserved_quantity (5 avail - 2 reserved = 3)
        beta_listing = next(item for item in listings if item.organization.id == beta_id)
        assert beta_listing.available_quantity == 5
        assert beta_listing.reserved_quantity == 2
        assert beta_listing.free_quantity == 3

        # Private org/inventory fields must NEVER be exposed in serialized payload
        serialized = res.model_dump()
        raw_json = str(serialized)
        assert "PRIVATE_BETA_ADDR" not in raw_json
        assert "private-beta@example.com" not in raw_json
        assert "PRIVATE_RACK_B04" not in raw_json
        assert "warehouse_location" not in serialized["matches"][0]["inventory_listings"][0]
        assert "address" not in serialized["matches"][0]["inventory_listings"][0]["organization"]
        assert "contact_email" not in serialized["matches"][0]["inventory_listings"][0]["organization"]

        # Including out-of-stock verified listings surfaces the 0-free-qty refurbished row
        res_all = find_exact_part_matches(db, "6205-2RS", caller_org_id=alpha_id, in_stock_only=False)
        assert len(res_all.matches[0].inventory_listings) == 4
        assert any(item.free_quantity == 0 for item in res_all.matches[0].inventory_listings)

        # Own-org unverified policy: default hides PENDING stock; include_own_unverified=True shows ONLY own org's
        res_own_hidden = find_exact_part_matches(db, "6205-2RS1", caller_org_id=alpha_id, include_own_unverified=False)
        assert res_own_hidden.matches[0].inventory_listings == []

        res_own_visible = find_exact_part_matches(db, "6205-2RS1", caller_org_id=alpha_id, include_own_unverified=True)
        assert len(res_own_visible.matches[0].inventory_listings) == 1
        assert res_own_visible.matches[0].inventory_listings[0].is_own_organization is True
        assert res_own_visible.matches[0].inventory_listings[0].free_quantity == 5

        # Cross-org caller (Factory Beta) STILL cannot see Factory Alpha's unverified stock even with flag=True
        res_beta_view = find_exact_part_matches(db, "6205-2RS1", caller_org_id=beta_id, include_own_unverified=True)
        assert res_beta_view.matches[0].inventory_listings == []


def test_part_with_no_inventory_optional_fields_and_db_error_handling(search_db: dict[str, object]) -> None:
    SessionLocal = search_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = search_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        res = find_exact_part_matches(db, "M12x1.5", caller_org_id=alpha_id)
        assert res.match_type == ExactMatchType.CANONICAL_PART_NUMBER
        assert res.matches[0].part.canonical_part_number == "M12X1.5"
        assert res.matches[0].part.manufacturer is None
        assert res.matches[0].part.description is None
        assert res.matches[0].inventory_listings == []
        assert res.matches[0].total_free_quantity == 0

    broken_db = MagicMock()
    broken_db.execute.side_effect = SQLAlchemyError("Database connection lost")
    with pytest.raises(SQLAlchemyError):
        find_exact_part_matches(broken_db, "6205-2RS", caller_org_id=UUID(int=0))
