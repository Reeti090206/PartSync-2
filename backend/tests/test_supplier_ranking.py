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
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.search.schemas import CanonicalPartSummary, SearchMatchTier
from app.modules.suppliers.ranking import rank_and_optionally_deduplicate_offers
from app.modules.suppliers.schemas import (
    StockDiscoveryOffer,
    SupplierProfilePublic,
    SupplierResponseMetrics,
    SupplierStatistics,
)


def _make_offer(
    *,
    supplier_id: UUID,
    supplier_name: str,
    inventory_id: UUID,
    part_id: UUID,
    part_number: str = "6205-2RS",
    match_tier: SearchMatchTier = SearchMatchTier.CANONICAL_PART_NUMBER,
    compat: CompatibilityClassification = CompatibilityClassification.EXACT,
    free_quantity: int = 10,
    distance_km: float | None = 12.0,
    unit_price: Decimal | None = Decimal("400.00"),
    currency: str | None = "INR",
    days_ago: float = 2.0,
    verified: bool = True,
) -> StockDiscoveryOffer:
    now = datetime.now(timezone.utc)
    return StockDiscoveryOffer(
        supplier=SupplierProfilePublic(
            id=supplier_id,
            name=supplier_name,
            org_type=OrgType.SUPPLIER,
            verification_status=VerificationStatus.VERIFIED if verified else VerificationStatus.PENDING,
            is_discoverable=True,
            city="Nagpur",
            state="Maharashtra",
            country="India",
            latitude=21.1,
            longitude=79.0,
            distance_km=distance_km,
            statistics=SupplierStatistics(),
        ),
        part=CanonicalPartSummary(
            id=part_id,
            canonical_part_number=part_number,
            name=f"Bearing {part_number}",
            category="Bearings",
            manufacturer="SKF",
            specs={},
            aliases=[],
            is_synthetic=False,
        ),
        inventory_id=inventory_id,
        free_quantity=free_quantity,
        unit="pcs",
        condition=PartCondition.NEW,
        unit_price=unit_price,
        currency=currency,
        last_verified_at=now - timedelta(days=days_ago),
        freshness_status="FRESH" if days_ago <= 7 else "STALE",
        location_label="Nagpur, Maharashtra, India",
        distance_km=distance_km,
        match_tier=match_tier,
        compatibility_classification=compat,
        is_valid_alternative=compat in {CompatibilityClassification.EXACT, CompatibilityClassification.POTENTIAL_ALTERNATIVE},
        requires_engineering_validation=compat != CompatibilityClassification.EXACT,
        is_fuzzy_match=match_tier == SearchMatchTier.FUZZY,
        compatibility_note="ok",
    )


def test_exact_match_ranks_above_fuzzy_and_incompatible_cannot_win() -> None:
    s1, s2, s3 = uuid4(), uuid4(), uuid4()
    p1 = uuid4()
    exact_offer = _make_offer(
        supplier_id=s1,
        supplier_name="Exact Far",
        inventory_id=uuid4(),
        part_id=p1,
        match_tier=SearchMatchTier.CANONICAL_PART_NUMBER,
        compat=CompatibilityClassification.EXACT,
        distance_km=80.0,
        unit_price=Decimal("450.00"),
    )
    fuzzy_offer = _make_offer(
        supplier_id=s2,
        supplier_name="Fuzzy Close Cheap",
        inventory_id=uuid4(),
        part_id=p1,
        match_tier=SearchMatchTier.FUZZY,
        compat=CompatibilityClassification.POTENTIAL_ALTERNATIVE,
        distance_km=2.0,
        unit_price=Decimal("200.00"),
    )
    incompatible_offer = _make_offer(
        supplier_id=s3,
        supplier_name="Incompatible Close",
        inventory_id=uuid4(),
        part_id=p1,
        match_tier=SearchMatchTier.FULL_TEXT,
        compat=CompatibilityClassification.INCOMPATIBLE,
        distance_km=1.0,
        unit_price=Decimal("100.00"),
    )

    ranked = rank_and_optionally_deduplicate_offers(
        [incompatible_offer, fuzzy_offer, exact_offer],
        min_quantity=3,
    )
    assert [o.supplier.name for o in ranked] == ["Exact Far", "Fuzzy Close Cheap", "Incompatible Close"]
    assert ranked[0].ranking_explanation is not None
    assert ranked[0].ranking_explanation.is_probability is False
    assert ranked[2].ranking_explanation is not None
    assert ranked[2].ranking_explanation.final_score <= 0.15
    assert any("Incompatible" in w for w in ranked[2].ranking_explanation.warnings)


def test_deduplication_by_supplier_keeps_best_and_counts_extras() -> None:
    sup_a = UUID("11111111-1111-1111-1111-111111111111")
    sup_b = UUID("22222222-2222-2222-2222-222222222222")
    p1 = uuid4()

    a_exact = _make_offer(
        supplier_id=sup_a,
        supplier_name="Supplier A",
        inventory_id=uuid4(),
        part_id=p1,
        match_tier=SearchMatchTier.CANONICAL_PART_NUMBER,
        compat=CompatibilityClassification.EXACT,
        free_quantity=10,
    )
    a_fuzzy = _make_offer(
        supplier_id=sup_a,
        supplier_name="Supplier A",
        inventory_id=uuid4(),
        part_id=uuid4(),
        part_number="6205-ZZ",
        match_tier=SearchMatchTier.FUZZY,
        compat=CompatibilityClassification.POTENTIAL_ALTERNATIVE,
        free_quantity=20,
    )
    b_exact = _make_offer(
        supplier_id=sup_b,
        supplier_name="Supplier B",
        inventory_id=uuid4(),
        part_id=p1,
        match_tier=SearchMatchTier.CANONICAL_PART_NUMBER,
        compat=CompatibilityClassification.EXACT,
        free_quantity=10,
    )

    deduped = rank_and_optionally_deduplicate_offers(
        [a_fuzzy, b_exact, a_exact],
        min_quantity=2,
        deduplicate_by_supplier=True,
    )
    assert len(deduped) == 2
    assert deduped[0].supplier.id == sup_a
    assert deduped[0].part.canonical_part_number == "6205-2RS"
    assert deduped[0].other_matching_listings_count == 1
    assert deduped[1].supplier.id == sup_b
    assert deduped[1].other_matching_listings_count == 0


def test_empirical_response_history_and_mixed_currencies_safe() -> None:
    s1, s2 = uuid4(), uuid4()
    p1 = uuid4()
    o1 = _make_offer(
        supplier_id=s1,
        supplier_name="Responsive INR",
        inventory_id=uuid4(),
        part_id=p1,
        currency="INR",
        unit_price=Decimal("400.00"),
    )
    o2 = _make_offer(
        supplier_id=s2,
        supplier_name="NoHistory USD",
        inventory_id=uuid4(),
        part_id=p1,
        currency="USD",
        unit_price=Decimal("8.00"),
    )
    metrics = {
        s1: SupplierResponseMetrics(rfqs_received=5, quotations_submitted=5, response_rate=1.0, avg_response_hours=3.0)
    }
    ranked = rank_and_optionally_deduplicate_offers([o2, o1], response_metrics_map=metrics)
    assert ranked[0].supplier.name == "Responsive INR"
    assert ranked[0].ranking_explanation is not None
    assert ranked[0].ranking_explanation.dimensions.response_rate == 1.0
    assert ranked[1].ranking_explanation is not None
    assert ranked[1].ranking_explanation.dimensions.response_rate is None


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


def test_recommendations_endpoint_returns_deduplicated_explainable_ranking() -> None:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def _on_conn(dbapi_conn, _rec):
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
                id=uuid4(),
                name="Alpha",
                org_type=OrgType.FACTORY,
                verification_status=VerificationStatus.VERIFIED,
                address="MIHAN",
                city="Nagpur",
                state="MH",
                country="India",
                latitude=21.0595,
                longitude=79.0480,
                location="POINT(79.0480 21.0595)",
                contact_email="a@example.com",
                is_discoverable=False,
            )
            sup = Organization(
                id=uuid4(),
                name="Butibori Bearings",
                org_type=OrgType.SUPPLIER,
                verification_status=VerificationStatus.VERIFIED,
                address="Butibori",
                city="Nagpur",
                state="MH",
                country="India",
                latitude=20.92,
                longitude=79.005,
                location="POINT(79.005 20.92)",
                contact_email="s@example.com",
                is_discoverable=True,
            )
            user = User(
                id=uuid4(),
                organization_id=buyer.id,
                email="u@a.com",
                password_hash="x",
                full_name="Buyer",
                role=UserRole.ORG_USER,
            )
            part = Part(
                id=uuid4(),
                canonical_part_number="6205-2RS",
                name="6205-2RS Bearing",
                category="Bearings",
                manufacturer="SKF",
            )
            db.add_all([buyer, sup, user, part])
            db.flush()
            db.add_all(
                [
                    Inventory(
                        id=uuid4(),
                        organization_id=sup.id,
                        part_id=part.id,
                        original_name="6205-2RS New",
                        available_quantity=10,
                        reserved_quantity=0,
                        unit_price=Decimal("400.00"),
                        condition=PartCondition.NEW,
                        verification_status=InventoryVerificationStatus.VERIFIED,
                    ),
                    Inventory(
                        id=uuid4(),
                        organization_id=sup.id,
                        part_id=part.id,
                        original_name="6205-2RS Refurb",
                        available_quantity=4,
                        reserved_quantity=0,
                        unit_price=Decimal("250.00"),
                        condition=PartCondition.REFURBISHED,
                        verification_status=InventoryVerificationStatus.VERIFIED,
                    ),
                ]
            )
            db.commit()
            token = create_access_token(user.id, buyer.id, UserRole.ORG_USER.value)

        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/suppliers/recommendations",
                headers={"Authorization": f"Bearer {token}"},
                json={"query": "6205-2RS", "min_quantity": 4},
            )
            assert resp.status_code == 200, resp.text
            items = resp.json()["items"]
            assert len(items) == 1
            assert items[0]["other_matching_listings_count"] == 1
            assert items[0]["ranking_explanation"]["is_probability"] is False
            assert len(items[0]["ranking_explanation"]["signals"]) >= 6
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
