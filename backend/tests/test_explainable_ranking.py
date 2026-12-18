from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from app.db.enums import InventoryVerificationStatus, OrgType, PartCondition, VerificationStatus
from app.db.models import Part
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.normalization.attributes import extract_technical_attributes
from app.modules.organizations.schemas import OrganizationPublic
from app.modules.search.ranking import SearchCandidateInput, rank_search_candidates
from app.modules.search.schemas import (
    CanonicalPartSummary,
    MatchedInventoryListing,
    RankingConfig,
    SearchMatchTier,
    TextMatchSignal,
)
from app.modules.search.service import search_parts
from tests.test_fuzzy_fts_search import hybrid_db  # noqa: F401  (reused SQLite fixture)


def _make_part_summary(
    *,
    pn: str,
    name: str,
    category: str = "Bearings",
    manufacturer: str | None = "SKF",
    description: str | None = None,
    specs: dict | None = None,
) -> CanonicalPartSummary:
    return CanonicalPartSummary(
        id=uuid4(),
        canonical_part_number=pn,
        name=name,
        category=category,
        manufacturer=manufacturer,
        description=description,
        specs=specs or {},
        aliases=[],
        is_synthetic=True,
    )


def _make_listing(
    part_id,
    *,
    free_qty: int = 5,
    verified_at: datetime,
    unit_price: Decimal | None = Decimal("400.00"),
) -> MatchedInventoryListing:
    org = OrganizationPublic(
        id=uuid4(),
        name="Verified Supplier",
        org_type=OrgType.SUPPLIER,
        verification_status=VerificationStatus.VERIFIED,
        city="Nagpur",
        state="Maharashtra",
        country="India",
        latitude=21.1458,
        longitude=79.0882,
        is_synthetic=True,
    )
    return MatchedInventoryListing(
        inventory_id=uuid4(),
        organization=org,
        part_id=part_id,
        original_part_number="PN",
        original_name="Listing",
        condition=PartCondition.NEW,
        available_quantity=free_qty,
        reserved_quantity=0,
        free_quantity=free_qty,
        unit_price=unit_price,
        currency="INR",
        verification_status=InventoryVerificationStatus.VERIFIED,
        last_verified_at=verified_at,
        is_synthetic=True,
    )


def test_exact_canonical_alias_and_mfg_always_rank_above_fuzzy_regardless_of_stock() -> None:
    now = datetime.now(timezone.utc)
    p_fuzzy = _make_part_summary(pn="6205-2RZ", name="Bearing 6205-2RZ")
    p_mfg = _make_part_summary(pn="SKF-6205-2RS", name="Bearing SKF 6205-2RS")
    p_alias = _make_part_summary(pn="6205-ALT", name="Bearing Alias")
    p_exact = _make_part_summary(pn="6205-2RS", name="Bearing 6205-2RS")

    ranked = rank_search_candidates(
        [
            SearchCandidateInput(
                part=p_fuzzy,
                match_tier=SearchMatchTier.FUZZY,
                text_signals=TextMatchSignal(part_number_similarity=0.95, matched_fields=["part_number"]),
                retrieval_explanation="fuzzy",
                inventory_listings=[_make_listing(p_fuzzy.id, free_qty=50, verified_at=now)],
            ),
            SearchCandidateInput(
                part=p_mfg,
                match_tier=SearchMatchTier.MANUFACTURER_QUALIFIED,
                text_signals=TextMatchSignal(matched_fields=["manufacturer_qualified"]),
                retrieval_explanation="mfg-exact",
                inventory_listings=[],
            ),
            SearchCandidateInput(
                part=p_alias,
                match_tier=SearchMatchTier.REGISTERED_ALIAS,
                text_signals=TextMatchSignal(matched_fields=["registered_alias"]),
                retrieval_explanation="alias-exact",
                inventory_listings=[],
            ),
            SearchCandidateInput(
                part=p_exact,
                match_tier=SearchMatchTier.CANONICAL_PART_NUMBER,
                text_signals=TextMatchSignal(matched_fields=["canonical_part_number"]),
                retrieval_explanation="canonical-exact",
                inventory_listings=[],
            ),
        ],
        reference_time=now,
    )

    assert [item.match_tier for item in ranked] == [
        SearchMatchTier.CANONICAL_PART_NUMBER,
        SearchMatchTier.REGISTERED_ALIAS,
        SearchMatchTier.MANUFACTURER_QUALIFIED,
        SearchMatchTier.FUZZY,
    ]
    assert ranked[0].relevance_score > ranked[1].relevance_score > ranked[2].relevance_score


def test_incompatible_result_is_demoted_never_valid_alternative_and_can_be_excluded() -> None:
    now = datetime.now(timezone.utc)
    target_specs = extract_technical_attributes(
        canonical_part_number="6205-2RS",
        name="SKF Bearing 6205-2RS",
        description="25x52x15 mm",
        category="Bearings",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "2RS"},
    )

    # High textual similarity + huge fresh stock, YET conflicting bore 30mm -> INCOMPATIBLE
    incompat = _make_part_summary(
        pn="6205-30MM-BAD",
        name="SKF Deep Groove Ball Bearing 6205-2RS Special",
        specs={"bore_mm": 30, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "2RS"},
    )
    valid_alt = _make_part_summary(
        pn="6205-ZZ",
        name="FAG Shielded Bearing",
        manufacturer="FAG",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "bearing_type": "DEEP_GROOVE_BALL", "seal_type": "ZZ"},
    )

    ranked = rank_search_candidates(
        [
            SearchCandidateInput(
                part=incompat,
                match_tier=SearchMatchTier.FULL_TEXT,
                text_signals=TextMatchSignal(fts_rank=0.98, matched_fields=["name", "description"]),
                retrieval_explanation="fts",
                inventory_listings=[_make_listing(incompat.id, free_qty=100, verified_at=now)],
            ),
            SearchCandidateInput(
                part=valid_alt,
                match_tier=SearchMatchTier.FUZZY,
                text_signals=TextMatchSignal(name_similarity=0.55, matched_fields=["name"]),
                retrieval_explanation="fuzzy",
                inventory_listings=[_make_listing(valid_alt.id, free_qty=3, verified_at=now)],
            ),
        ],
        explicit_target_specs=target_specs,
        explicit_target_category="Bearings",
        reference_time=now,
    )

    assert ranked[0].part.canonical_part_number == "6205-ZZ"
    assert ranked[0].compatibility_classification == CompatibilityClassification.POTENTIAL_ALTERNATIVE
    assert ranked[0].is_valid_alternative is True

    assert ranked[1].part.canonical_part_number == "6205-30MM-BAD"
    assert ranked[1].compatibility_classification == CompatibilityClassification.INCOMPATIBLE
    assert ranked[1].is_valid_alternative is False
    assert ranked[1].dimensions.is_valid_alternative is False
    assert any("INCOMPATIBLE" in s for s in ranked[1].ranking_explanation.negative_signals)

    filtered = rank_search_candidates(
        [
            SearchCandidateInput(
                part=incompat,
                match_tier=SearchMatchTier.FULL_TEXT,
                text_signals=TextMatchSignal(fts_rank=0.98, matched_fields=["name"]),
                retrieval_explanation="fts",
                inventory_listings=[],
            ),
            SearchCandidateInput(
                part=valid_alt,
                match_tier=SearchMatchTier.FUZZY,
                text_signals=TextMatchSignal(name_similarity=0.55, matched_fields=["name"]),
                retrieval_explanation="fuzzy",
                inventory_listings=[],
            ),
        ],
        explicit_target_specs=target_specs,
        explicit_target_category="Bearings",
        exclude_incompatible=True,
        reference_time=now,
    )
    assert [i.part.canonical_part_number for i in filtered] == ["6205-ZZ"]


def test_availability_freshness_manufacturer_and_fts_vs_fuzzy_ranking() -> None:
    now = datetime.now(timezone.utc)
    fresh_stocked = _make_part_summary(pn="PART-FRESH", name="Conveyor Motor", category="Motors", manufacturer="SIEMENS")
    stale_low = _make_part_summary(pn="PART-STALE", name="Conveyor Motor", category="Motors", manufacturer="ABB")
    out_of_stock = _make_part_summary(pn="PART-NONE", name="Conveyor Motor", category="Motors", manufacturer="ABB")

    ranked = rank_search_candidates(
        [
            SearchCandidateInput(
                part=out_of_stock,
                match_tier=SearchMatchTier.FUZZY,
                text_signals=TextMatchSignal(name_similarity=0.75, matched_fields=["name"]),
                retrieval_explanation="fuzzy",
                inventory_listings=[],
            ),
            SearchCandidateInput(
                part=stale_low,
                match_tier=SearchMatchTier.FULL_TEXT,
                text_signals=TextMatchSignal(fts_rank=0.75, matched_fields=["name"]),
                retrieval_explanation="fts",
                inventory_listings=[
                    _make_listing(stale_low.id, free_qty=2, verified_at=now - timedelta(days=120), unit_price=None)
                ],
            ),
            SearchCandidateInput(
                part=fresh_stocked,
                match_tier=SearchMatchTier.FULL_TEXT,
                text_signals=TextMatchSignal(fts_rank=0.75, manufacturer_similarity=1.0, matched_fields=["name", "manufacturer"]),
                retrieval_explanation="fts",
                inventory_listings=[
                    _make_listing(fresh_stocked.id, free_qty=20, verified_at=now - timedelta(hours=4))
                ],
            ),
        ],
        norm_mfg_filter="SIEMENS",
        reference_time=now,
    )

    assert [item.part.canonical_part_number for item in ranked] == [
        "PART-FRESH",
        "PART-STALE",
        "PART-NONE",
    ]
    assert ranked[0].dimensions.stock_availability.freshness_status == "FRESH"
    assert ranked[1].dimensions.stock_availability.freshness_status == "STALE"
    assert any("stale" in n.lower() for n in ranked[1].ranking_explanation.negative_signals)
    assert ranked[2].dimensions.stock_availability.freshness_status == "NO_STOCK"
    assert ranked[2].ranking_explanation.inventory_availability_contribution == 0.0
    assert any("Zero verified free stock" in d or "No verified free stock" in d for d in ranked[2].ranking_explanation.negative_signals)


def test_explainability_payload_accuracy_and_separated_dimensions() -> None:
    now = datetime.now(timezone.utc)
    part = _make_part_summary(pn="M12-BOLT", name="Hex Cap Screw M12x1.5", category="Fasteners", manufacturer="BOSCH")
    ranked = rank_search_candidates(
        [
            SearchCandidateInput(
                part=part,
                match_tier=SearchMatchTier.CANONICAL_PART_NUMBER,
                text_signals=TextMatchSignal(matched_fields=["canonical_part_number"]),
                retrieval_explanation="exact",
                inventory_listings=[
                    _make_listing(part.id, free_qty=5, verified_at=now, unit_price=Decimal("45.00")),
                    _make_listing(part.id, free_qty=5, verified_at=now, unit_price=Decimal("52.00")),
                ],
            )
        ],
        ranking_config=RankingConfig(),
        reference_time=now,
    )

    item = ranked[0]
    exp = item.ranking_explanation
    assert exp.is_probability is False
    assert "not a probability" in exp.score_note.lower()
    assert item.relevance_score == exp.final_score
    assert 0.0 <= exp.final_score <= 1.0
    assert exp.inventory_availability_contribution > 0.0
    assert exp.inventory_freshness_contribution > 0.0
    assert len(exp.signals) == 8
    assert len(exp.matching_signals) >= 2
    assert len(exp.ranking_reasons) >= 1

    # Separated dimensions never fabricate distance, delivery, or collapsed conflicting price
    dims = item.dimensions
    assert dims.search_relevance == item.relevance_score
    assert dims.technical_compatibility == item.compatibility_classification
    assert dims.stock_availability.total_free_quantity == 10
    assert dims.distance_km is None
    assert dims.delivery_estimate is None
    assert dims.unit_price is None  # Conflicting listing prices 45.00 vs 52.00 are not fabricated into one


def test_deterministic_tie_breaking_when_scores_are_identical() -> None:
    now = datetime.now(timezone.utc)
    p_z = _make_part_summary(pn="PART-Z", name="Bracket", category="Hardware", manufacturer=None)
    p_a = _make_part_summary(pn="PART-A", name="Bracket", category="Hardware", manufacturer=None)

    ranked = rank_search_candidates(
        [
            SearchCandidateInput(
                part=p_z,
                match_tier=SearchMatchTier.FUZZY,
                text_signals=TextMatchSignal(name_similarity=0.6, matched_fields=["name"]),
                retrieval_explanation="fuzzy",
                inventory_listings=[],
            ),
            SearchCandidateInput(
                part=p_a,
                match_tier=SearchMatchTier.FUZZY,
                text_signals=TextMatchSignal(name_similarity=0.6, matched_fields=["name"]),
                retrieval_explanation="fuzzy",
                inventory_listings=[],
            ),
        ],
        reference_time=now,
    )

    assert ranked[0].relevance_score == ranked[1].relevance_score
    assert [i.part.canonical_part_number for i in ranked] == ["PART-A", "PART-Z"]


def test_end_to_end_search_parts_ranking_with_target_part_and_pagination(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    target_2rs = Part(
        id=uuid4(),
        canonical_part_number="TARGET-6205-2RS",
        name="Target 6205-2RS",
        category="Bearings",
        manufacturer="SKF",
        specs={"bore_mm": 25, "od_mm": 52, "width_mm": 15, "seal_type": "2RS"},
    )

    with SessionLocal() as db:  # type: ignore[operator]
        # 1. Exact query vs related/alternative bearings
        res = search_parts(
            db,
            "6205-2RS",
            caller_org_id=alpha_id,
            page=1,
            page_size=2,
        )
        assert res.exact_match_found is True
        assert res.items[0].part.canonical_part_number == "6205-2RS"
        assert res.items[0].compatibility_classification == CompatibilityClassification.EXACT
        assert res.items[0].dimensions.distance_km is None
        assert res.items[0].ranking_explanation.is_probability is False

        # 2. Text search against target_2rs highlights 6205-ZZ as POTENTIAL_ALTERNATIVE & supports pagination
        p1 = search_parts(
            db,
            "ball bearing",
            caller_org_id=alpha_id,
            target_part=target_2rs,
            page=1,
            page_size=2,
        )
        p2 = search_parts(
            db,
            "ball bearing",
            caller_org_id=alpha_id,
            target_part=target_2rs,
            page=2,
            page_size=2,
        )
        assert p1.total == 3
        assert len(p1.items) == 2
        assert len(p2.items) == 1
        all_items = p1.items + p2.items
        assert {i.part.id for i in p1.items}.isdisjoint({i.part.id for i in p2.items})
        zz_item = next(i for i in all_items if i.part.canonical_part_number == "6205-ZZ")
        assert zz_item.compatibility_classification == CompatibilityClassification.POTENTIAL_ALTERNATIVE
        assert zz_item.is_valid_alternative is True
        assert zz_item.requires_engineering_validation is True
