from datetime import datetime, timezone
from uuid import uuid4

from geoalchemy2 import Geography
from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Part, PartAlias
from app.modules.normalization.rules import (
    build_part_number_compact_key,
    normalize_alias_part_number,
    normalize_manufacturer,
    normalize_part_identifier,
    normalize_part_number,
    normalize_search_query,
    strip_manufacturer_prefix,
    tokenize_search_query,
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


def test_part_number_case_whitespace_and_separators() -> None:
    assert normalize_part_number("6205-2rs") == "6205-2RS"
    assert normalize_part_number("  6205 - 2RS  ") == "6205-2RS"
    assert normalize_part_number("6205   2rs") == "6205-2RS"
    assert normalize_part_number("6205_2rs") == "6205-2RS"
    assert normalize_part_number("6205/2rs") == "6205-2RS"
    assert normalize_part_number("6205\\2rs") == "6205-2RS"
    assert normalize_part_number("6205--__//2rs") == "6205-2RS"
    assert normalize_part_number("SKF 6205 2RS1") == "SKF-6205-2RS1"
    assert normalize_part_number("  (6205-2RS), ") == "6205-2RS"


def test_part_number_unicode_and_decimal_preservation() -> None:
    # Fullwidth characters and Unicode en-dash / em-dash
    assert normalize_part_number("６２０５－２ｒｓ") == "6205-2RS"
    assert normalize_part_number("6205\u20132rs") == "6205-2RS"
    assert normalize_part_number("6205\u20142RS") == "6205-2RS"
    assert normalize_part_number("6205\u00a02rs") == "6205-2RS"

    # Decimal values in metric/thread/size identifiers stay intact
    assert normalize_part_number("M12x1.5") == "M12X1.5"
    assert normalize_part_number("M12x1.75") == "M12X1.75"
    assert normalize_part_number("M12x1.5") != normalize_part_number("M12x1.75")
    assert normalize_part_number("6205.2RS") == "6205.2RS"
    assert normalize_part_number("SKF.6205") == "SKF-6205"


def test_part_number_empty_none_and_invalid_inputs() -> None:
    for invalid in (None, "", "   ", "\t\n", "---", "///", "___", "!!!", 6205, 12.34, True, ["6205"], {"pn": "6205"}):
        assert normalize_part_number(invalid) is None
        assert normalize_alias_part_number(invalid) is None
        assert normalize_search_query(invalid) is None
        assert tokenize_search_query(invalid) == []


def test_distinct_identifiers_are_never_merged() -> None:
    # Seal / variant differences must remain distinct
    assert normalize_part_number("6205-2RS") != normalize_part_number("6205-ZZ")
    assert normalize_part_number("6205-2RS") != normalize_part_number("6205-2RS1")
    assert normalize_part_number("6205") != normalize_part_number("6205-2RS")

    # Separator boundary differences must remain distinct
    assert normalize_part_number("12-34") == "12-34"
    assert normalize_part_number("123-4") == "123-4"
    assert normalize_part_number("12-34") != normalize_part_number("123-4")

    assert normalize_part_number("6205-2RS") != normalize_part_number("62052RS")
    assert normalize_part_number("ABB-100") != normalize_part_number("SKF-100")

    # Compact lookup key is explicitly separate from authoritative normalization
    assert build_part_number_compact_key("6205-2RS") == "62052RS"
    assert build_part_number_compact_key("6205 2RS") == "62052RS"


def test_manufacturer_and_alias_handling() -> None:
    assert normalize_manufacturer("  skf  ") == "SKF"
    assert normalize_manufacturer("Schneider   Electric SE") == "SCHNEIDER ELECTRIC SE"
    assert normalize_manufacturer("  ---  ") is None

    # Manufacturer prefix stripping only applies when manufacturer explicitly matches
    assert strip_manufacturer_prefix("SKF 6205-2RS1", "SKF") == "6205-2RS1"
    assert strip_manufacturer_prefix("FAG 6205-2RS1", "SKF") == "FAG-6205-2RS1"
    assert strip_manufacturer_prefix("6205-2RS1", None) == "6205-2RS1"

    ident = normalize_part_identifier("  skf 6205_2rs1 ", manufacturer="SKF")
    assert ident.original == "  skf 6205_2rs1 "
    assert ident.normalized == "SKF-6205-2RS1"
    assert ident.without_manufacturer == "6205-2RS1"
    assert ident.compact_key == "SKF62052RS1"
    assert ident.is_valid is True

    invalid_ident = normalize_part_identifier(None)
    assert invalid_ident.is_valid is False
    assert invalid_ident.original is None


def test_natural_language_search_query_normalization() -> None:
    assert (
        normalize_search_query("  Deep   Groove  Ball Bearing, 25x52x15 mm! ")
        == "deep groove ball bearing 25x52x15 mm"
    )
    assert (
        normalize_search_query("SKF 6205-2RS1 (Rubber Seal); 25.4mm")
        == "skf 6205-2rs1 rubber seal 25.4mm"
    )
    assert (
        normalize_search_query("1/2 inch BSP brass valve — 24V")
        == "1/2 inch bsp brass valve 24v"
    )
    assert (
        normalize_search_query("Siemens 3-Phase Motor 5.5kW")
        == "siemens 3-phase motor 5.5kw"
    )
    assert tokenize_search_query("SKF 6205-2RS1 (Rubber Seal)") == [
        "skf",
        "6205-2rs1",
        "rubber",
        "seal",
    ]


def test_normalization_is_deterministic_and_preserves_db_originals() -> None:
    sample = "  skf   6205 / 2rs1  "
    assert normalize_part_number(sample) == normalize_part_number(normalize_part_number(sample))

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(Part, "before_insert")
    def _set_part_ts(_mapper: object, _conn: object, target: Part) -> None:
        now = datetime.now(timezone.utc)
        target.created_at = target.created_at or now
        target.updated_at = target.updated_at or now

    @event.listens_for(PartAlias, "before_insert")
    def _set_alias_ts(_mapper: object, _conn: object, target: PartAlias) -> None:
        target.created_at = target.created_at or datetime.now(timezone.utc)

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
    Base.metadata.create_all(bind=engine, checkfirst=True)

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    part_id = uuid4()
    raw_alias = "SKF 6205 2RS1"
    with SessionLocal() as db:
        db.add(
            Part(
                id=part_id,
                canonical_part_number="6205-2RS1",
                name="Deep Groove Ball Bearing 6205-2RS1",
                category="Bearings",
                manufacturer="SKF",
                specs="{}",
            )
        )
        db.add(PartAlias(id=uuid4(), part_id=part_id, alias_part_number=raw_alias))
        db.commit()

        stored_alias = db.execute(select(PartAlias).where(PartAlias.part_id == part_id)).scalar_one()
        # Database retains exact original alias formatting; normalization operates purely as a helper
        assert stored_alias.alias_part_number == raw_alias
        assert normalize_alias_part_number(stored_alias.alias_part_number) == "SKF-6205-2RS1"
        assert strip_manufacturer_prefix(stored_alias.alias_part_number, "SKF") == "6205-2RS1"
