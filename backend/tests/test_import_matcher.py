from uuid import uuid4

from app.db.enums import ImportMatchStatus
from app.modules.imports.matcher import create_canonical_part_safely, resolve_import_row_part
from tests.test_fuzzy_fts_search import hybrid_db  # noqa: F401  (reused SQLite search fixture)


def test_resolve_import_row_exact_canonical_alias_and_manufacturer(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # 1. Canonical exact match (formatting variant -> still exact, no manual review needed)
        res_canon = resolve_import_row_part(
            db,
            raw_part_number=" 6205 2rs ",
            raw_name="SKF Bearing",
            raw_manufacturer="SKF",
            category="Bearings",
            caller_org_id=alpha_id,
        )
        assert res_canon.match_status == ImportMatchStatus.EXACT_CANONICAL
        assert res_canon.matched_part_id is not None
        assert res_canon.requires_manual_review is False

        # 2. Registered alias exact match ('6205 DDU' -> canonical 6205-2RS)
        res_alias = resolve_import_row_part(
            db,
            raw_part_number="6205 DDU",
            raw_name="NSK Bearing Cross Ref",
            raw_manufacturer=None,
            category="Bearings",
            caller_org_id=alpha_id,
        )
        assert res_alias.match_status == ImportMatchStatus.EXACT_ALIAS
        assert res_alias.matched_part_id == res_canon.matched_part_id
        assert res_alias.requires_manual_review is False

        # 3. Manufacturer-qualified exact match ('SKF-6205-2RS')
        res_mfg = resolve_import_row_part(
            db,
            raw_part_number="SKF-6205-2RS",
            raw_name="Radial Bearing",
            raw_manufacturer="SKF",
            category="Bearings",
            caller_org_id=alpha_id,
        )
        assert res_mfg.match_status == ImportMatchStatus.EXACT_MANUFACTURER
        assert res_mfg.matched_part_id == res_canon.matched_part_id
        assert res_mfg.requires_manual_review is False


def test_fuzzy_candidates_never_auto_link_and_unmatched_requires_review(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]
    alpha_id = hybrid_db["alpha_id"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # Typo '6205-2RZ' discovers fuzzy candidates, MUST set matched_part_id=None and manual review
        res_fuzzy = resolve_import_row_part(
            db,
            raw_part_number="6205-2RZ",
            raw_name="Deep Groove Ball Bearing",
            raw_manufacturer="SKF",
            category="Bearings",
            caller_org_id=alpha_id,
        )
        assert res_fuzzy.match_status == ImportMatchStatus.FUZZY_CANDIDATES
        assert res_fuzzy.matched_part_id is None
        assert res_fuzzy.requires_manual_review is True
        assert len(res_fuzzy.candidates) >= 1
        assert "never auto-linked" in res_fuzzy.explanation.lower()

        # Unknown part -> UNMATCHED + requires manual review
        res_unknown = resolve_import_row_part(
            db,
            raw_part_number="XYZ-998877-UNIQUE",
            raw_name="Custom Hydraulic Manifold Block",
            raw_manufacturer="Parker",
            category="Hydraulics",
            caller_org_id=alpha_id,
        )
        assert res_unknown.match_status == ImportMatchStatus.UNMATCHED
        assert res_unknown.matched_part_id is None
        assert res_unknown.requires_manual_review is True


def test_create_canonical_part_safely_prevents_duplicates(
    hybrid_db: dict[str, object],
) -> None:
    SessionLocal = hybrid_db["SessionLocal"]  # type: ignore[assignment]

    with SessionLocal() as db:  # type: ignore[operator]
        # Attempting to create '6205-2RS' or alias '6205 DDU' reuses existing part (was_created=False)
        existing_by_pn, created_1 = create_canonical_part_safely(
            db,
            raw_part_number="6205 2rs",
            name="Ball Bearing 6205-2RS",
            category="Bearings",
            manufacturer="SKF",
        )
        assert created_1 is False
        assert existing_by_pn.canonical_part_number == "6205-2RS"

        existing_by_alias, created_2 = create_canonical_part_safely(
            db,
            raw_part_number="6205 DDU",
            name="NSK 6205",
            category="Bearings",
            manufacturer=None,
        )
        assert created_2 is False
        assert existing_by_alias.id == existing_by_pn.id

        # Genuinely new part is created safely, and immediate second call reuses it idempotently
        created_part, created_3 = create_canonical_part_safely(
            db,
            raw_part_number=" 6208 2rs ",
            name="Deep Groove Ball Bearing 6208-2RS",
            category="Bearings",
            manufacturer="fag",
            specs={"bore_mm": 40, "od_mm": 80, "width_mm": 18, "ambiguous_values": ["ignored"]},
            is_synthetic=True,
        )
        assert created_3 is True
        assert created_part.canonical_part_number == "6208-2RS"
        assert created_part.manufacturer == "FAG"
        assert "ambiguous_values" not in created_part.specs
        assert created_part.specs["bore_mm"] == 40

        reused_part, created_4 = create_canonical_part_safely(
            db,
            raw_part_number="6208-2RS",
            name="Duplicate 6208",
            category="Bearings",
            manufacturer="FAG",
        )
        assert created_4 is False
        assert reused_part.id == created_part.id
