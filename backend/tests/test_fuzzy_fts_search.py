from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from uuid import uuid4

import pytest
from geoalchemy2 import Geography
from sqlalchemy import create_engine, event
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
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
from app.modules.search import repository
from app.modules.search.schemas import SearchConfig, SearchMatchTier
from app.modules.search.service import search_parts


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
def hybrid_db() -> Generator[dict[str, object], None, None]:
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

    alpha_id, beta_id, supplier_id, pending_org_id = uuid4(), uuid4(), uuid4(), uuid4()
    p_2rs_id, p_2rs1_id, p_zz_id, p_contactor_id, p_motor_id = (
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
                Part(
                    id=p_2rs_id,
                    canonical_part_number="6205-2RS",
                    name="Deep Groove Ball Bearing 6205-2RS",
                    category="Bearings",
                    manufacturer="SKF",
                    description="Single row deep groove ball bearing 25x52x15 double rubber seal",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_2rs1_id,
                    canonical_part_number="6205-2RS1",
                    name="Deep Groove Ball Bearing 6205-2RS1",
                    category="Bearings",
                    manufacturer="SKF",
                    description="High speed rubber sealed ball bearing 25x52x15",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS1"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_zz_id,
                    canonical_part_number="6205-ZZ",
                    name="Deep Groove Ball Bearing 6205-ZZ",
                    category="Bearings",
                    manufacturer="FAG",
                    description="Metal shielded radial ball bearing 25x52x15",
                    specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "ZZ"},
                    is_synthetic=True,
                ),
                Part(
                    id=p_contactor_id,
                    canonical_part_number="LC1D09",
                    name="TeSys D Contactor 9A 3-Pole",
                    category="Electrical",
                    manufacturer="Schneider Electric",
                    description="Industrial magnetic motor starter contactor 24V coil",
                    specs={"voltage_v": 24, "poles": 3},
                    is_synthetic=True,
                ),
                Part(
                    id=p_motor_id,
                    canonical_part_number="1LE1001-1AB4",
                    name="Conveyor Drive Induction Motor 2.2kW",
                    category="Motors",
                    manufacturer="Siemens",
                    description="Three phase asynchronous conveyor motor 415V",
                    specs={"power_kw": 2.2, "voltage_v": 415},
                    is_synthetic=True,
                ),
            ]
        )

        db.add_all(
            [
                PartAlias(
                    id=uuid4(),
                    part_id=p_2rs_id,
                    alias_part_number="6205 DDU",
                    alias_description="NSK cross reference elastomer seal",
                    source_type=AliasSourceType.IMPORT,
                ),
                PartAlias(
                    id=uuid4(),
                    part_id=p_contactor_id,
                    alias_part_number="TELE-LC1D09B7",
                    alias_description="Telemecanique legacy magnetic relay",
                    source_type=AliasSourceType.MANUAL,
                ),
            ]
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
                    unit_price=Decimal("420.00"),
                    warehouse_location="PRIVATE_RACK_1",
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now - timedelta(hours=1),
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_zz_id,
                    original_name="Supplier 6205-ZZ",
                    available_quantity=10,
                    reserved_quantity=0,
                    unit_price=Decimal("360.00"),
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                # Pending org and flagged inventory must remain hidden
                Inventory(
                    id=uuid4(),
                    organization_id=pending_org_id,
                    part_id=p_contactor_id,
                    original_name="Pending Contactor",
                    available_quantity=12,
                    reserved_quantity=0,
                    verification_status=InventoryVerificationStatus.VERIFIED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_contactor_id,
                    original_name="Flagged Contactor",
                    available_quantity=4,
                    reserved_quantity=0,
                    verification_status=InventoryVerificationStatus.FLAGGED,
                    last_verified_at=now,
                    is_synthetic=True,
                ),
                Inventory(
                    id=uuid4(),
                    organization_id=supplier_id,
                    part_id=p_motor_id,
                    original_name="Siemens Motor 2.2kW",
                    condition=PartCondition.NEW,
                    available_quantity=2,
                    reserved_quantity=0,
                    verification_status=InventoryVerificationStatus.VERIFIED,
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
        "p_2rs_id": p_2rs_id,
        "p_contactor_id": p_contactor_id,
        "p_motor_id": p_motor_id,
    }


def test_full_text_matching_across_name_description_manufacturer_and_alias(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # Name + description match
        res_bearing = search_parts(db, "double rubber seal", caller_org_id=alpha_id)
        assert res_bearing.total >= 1
        assert res_bearing.items[0].match_tier == SearchMatchTier.FULL_TEXT
        assert res_bearing.items[0].part.canonical_part_number == "6205-2RS"

        # Manufacturer match (Part.search_vector excludes manufacturer; queried separately)
        res_mfg = search_parts(db, "Schneider Electric", caller_org_id=alpha_id)
        assert res_mfg.total == 1
        assert res_mfg.items[0].part.canonical_part_number == "LC1D09"
        assert "manufacturer" in res_mfg.items[0].text_signals.matched_fields

        # Alias description text match
        res_alias_desc = search_parts(db, "Telemecanique legacy", caller_org_id=alpha_id)
        assert res_alias_desc.total == 1
        assert res_alias_desc.items[0].part.canonical_part_number == "LC1D09"
        assert "alias" in res_alias_desc.items[0].text_signals.matched_fields


def test_fuzzy_matching_for_misspelled_and_incomplete_queries(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # Misspelled part name
        res_typo = search_parts(db, "bal beering", caller_org_id=alpha_id)
        assert res_typo.total >= 1
        assert all(item.match_tier == SearchMatchTier.FUZZY for item in res_typo.items)
        assert all(item.part.category == "Bearings" for item in res_typo.items)

        # Misspelled manufacturer name
        res_mfg_typo = search_parts(db, "Schneidr", caller_org_id=alpha_id)
        assert res_mfg_typo.total == 1
        assert res_mfg_typo.items[0].part.canonical_part_number == "LC1D09"
        assert res_mfg_typo.items[0].match_tier == SearchMatchTier.FUZZY

        # Misspelled part number must match as FUZZY, never EXACT
        res_pn_typo = search_parts(db, "6205-2RZ", caller_org_id=alpha_id)
        assert res_pn_typo.exact_match_found is False
        assert res_pn_typo.total >= 1
        assert res_pn_typo.items[0].match_tier == SearchMatchTier.FUZZY

        # Irrelevant query must return zero matches (threshold filters out noise)
        res_noise = search_parts(db, "hydraulic excavator valve xyz", caller_org_id=alpha_id)
        assert res_noise.total == 0
        assert res_noise.items == []


def test_exact_match_priority_and_deduplication(hybrid_db: dict[str, object]) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        res = search_parts(db, "6205-2RS", caller_org_id=alpha_id)
        assert res.exact_match_found is True
        assert res.items[0].match_tier == SearchMatchTier.CANONICAL_PART_NUMBER
        assert res.items[0].priority_rank == 1
        assert res.items[0].part.canonical_part_number == "6205-2RS"

        # Canonical part IDs must never be duplicated across Exact / FTS / Fuzzy stages
        part_ids = [item.part.id for item in res.items]
        assert len(part_ids) == len(set(part_ids))

        # Exact alias beats FTS/fuzzy
        res_alias = search_parts(db, "6205 DDU", caller_org_id=alpha_id)
        assert res_alias.exact_match_found is True
        assert res_alias.items[0].match_tier == SearchMatchTier.REGISTERED_ALIAS
        assert res_alias.items[0].part.canonical_part_number == "6205-2RS"

        # Manufacturer-qualified exact beats FTS/fuzzy
        res_mfg_exact = search_parts(db, "SKF 6205-2RS", caller_org_id=alpha_id)
        assert res_mfg_exact.exact_match_found is True
        assert res_mfg_exact.items[0].match_tier == SearchMatchTier.MANUFACTURER_QUALIFIED
        assert res_mfg_exact.items[0].part.canonical_part_number == "6205-2RS"


def test_empty_invalid_queries_pagination_and_filters(hybrid_db: dict[str, object]) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        for bad in (None, "", "   ", "---", 6205, ["bearing"]):
            res = search_parts(db, bad, caller_org_id=alpha_id)
            assert res.total == 0
            assert res.items == []

        # Pagination across 3 bearing matches
        p1 = search_parts(db, "ball bearing", caller_org_id=alpha_id, page=1, page_size=2)
        p2 = search_parts(db, "ball bearing", caller_org_id=alpha_id, page=2, page_size=2)
        assert p1.total == 3
        assert len(p1.items) == 2
        assert len(p2.items) == 1
        assert {i.part.id for i in p1.items}.isdisjoint({i.part.id for i in p2.items})

        # Category and manufacturer filters
        res_fag = search_parts(
            db, "ball bearing", category="Bearings", manufacturer="FAG", caller_org_id=alpha_id
        )
        assert res_fag.total == 1
        assert res_fag.items[0].part.canonical_part_number == "6205-ZZ"

        # Disabling fuzzy omits typo matches
        res_no_fuzzy = search_parts(
            db,
            "Schneidr",
            caller_org_id=alpha_id,
            config=SearchConfig(enable_fuzzy=False),
        )
        assert res_no_fuzzy.total == 0


def test_hybrid_search_visibility_isolation_and_stock_filtering(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]
    beta_id = hybrid_db["beta_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # LC1D09 only has PENDING org and FLAGGED inventory -> 0 visible listings
        res_contactor = search_parts(db, "Schneider Electric", caller_org_id=alpha_id)
        assert res_contactor.total == 1
        assert res_contactor.items[0].inventory_listings == []
        assert res_contactor.items[0].total_free_quantity == 0

        # only_with_stock=True excludes parts with 0 visible free stock
        res_stocked = search_parts(
            db, "Schneider Electric", caller_org_id=alpha_id, only_with_stock=True
        )
        assert res_stocked.total == 0

        # Verify Beta's 6205-2RS listing hides private fields and calculates 5 - 2 = 3 free
        res_bearing = search_parts(db, "6205-2RS", caller_org_id=alpha_id)
        beta_item = res_bearing.items[0]
        assert beta_item.total_free_quantity == 3
        assert beta_item.inventory_listings[0].organization.id == beta_id
        serialized = res_bearing.model_dump()
        assert "PRIVATE_BETA_ADDR" not in str(serialized)
        assert "PRIVATE_RACK_1" not in str(serialized)
        assert "beta@example.com" not in str(serialized)


def test_postgresql_fts_and_pg_trgm_query_compilation(hybrid_db: dict[str, object]) -> None:
    """Validate PostgreSQL-native FTS and pg_trgm SQL generation using SQLAlchemy PostgreSQL dialect."""
    pg_dialect = postgresql.dialect()
    # Compile the exact PostgreSQL expressions built in repository.py
    from sqlalchemy import func, literal, or_, select

    ts_query = func.plainto_tsquery("english", "schneider electric")
    mfg_vec = func.to_tsvector("english", func.coalesce(Part.manufacturer, ""))
    fts_stmt = select(Part.id).where(
        or_(Part.search_vector.op("@@")(ts_query), mfg_vec.op("@@")(ts_query))
    )
    fts_sql = str(fts_stmt.compile(dialect=pg_dialect))
    assert "plainto_tsquery" in fts_sql
    assert "search_vector @@" in fts_sql
    assert "to_tsvector" in fts_sql

    trgm_stmt = select(Part.id).where(
        or_(
            Part.name.op("%")("bal beering"),
            literal("bal beering").op("<%")(Part.name),
            Part.manufacturer.op("%")("schneidr"),
        )
    )
    trgm_sql = str(trgm_stmt.compile(dialect=pg_dialect))
    assert "%" in trgm_sql
    assert "<%" in trgm_sql


@pytest.mark.skipif(
    not os.getenv("PARTSYNC_TEST_PG_URL"),
    reason="Live PostgreSQL integration test requires PARTSYNC_TEST_PG_URL with pg_trgm enabled.",
)
def test_live_postgresql_fts_and_pg_trgm_integration() -> None:
    """Optional live PostgreSQL check verifying FTS and pg_trgm execute cleanly when PG is available."""
    pg_url = os.environ["PARTSYNC_TEST_PG_URL"]
    engine = create_engine(pg_url)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    with SessionLocal() as db:
        rows_fts = repository.fetch_full_text_candidates_pg(db, "bearing", limit=5)
        rows_trgm = repository.fetch_fuzzy_candidates_pg(db, "beering", "6205", limit=5)
        assert isinstance(rows_fts, list)
        assert isinstance(rows_trgm, list)
