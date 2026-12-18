from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.exceptions import not_found
from app.modules.compatibility.service import compare_parts
from app.modules.inventory.models import Inventory
from app.modules.normalization.attributes import (
    ExtractedTechnicalSpecs,
    extract_technical_attributes,
)
from app.modules.normalization.models import Part
from app.modules.normalization.rules import (
    build_part_number_compact_key,
    normalize_alias_part_number,
    normalize_manufacturer,
    normalize_part_number,
    normalize_search_query,
    strip_manufacturer_prefix,
    tokenize_search_query,
)
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.organizations.schemas import OrganizationPublic
from app.modules.search import repository
from app.modules.search.ranking import SearchCandidateInput, rank_search_candidates
from app.modules.search.schemas import (
    CanonicalPartSummary,
    ExactMatchCandidate,
    ExactMatchType,
    ExactPartSearchResult,
    MatchedInventoryListing,
    PartCompareRequest,
    PartCompareResponse,
    PartComparisonItem,
    PartSearchItem,
    PartSearchRequest,
    PartSearchResponse,
    RankingConfig,
    SearchConfig,
    SearchMatchTier,
    TextMatchSignal,
)


_TIER_PRIORITY_RANK: Dict[SearchMatchTier, int] = {
    SearchMatchTier.CANONICAL_PART_NUMBER: 1,
    SearchMatchTier.REGISTERED_ALIAS: 2,
    SearchMatchTier.MANUFACTURER_QUALIFIED: 3,
    SearchMatchTier.FULL_TEXT: 4,
    SearchMatchTier.FUZZY: 5,
}


def _manufacturer_matches(
    part_manufacturer: Optional[str],
    expected_norm_mfg: Optional[str],
) -> bool:
    """When an explicit manufacturer filter is given, require an exact normalized match."""
    if expected_norm_mfg is None:
        return True
    if part_manufacturer is None:
        return False
    return normalize_manufacturer(part_manufacturer) == expected_norm_mfg


def _extract_suffix_compact_candidates(norm_pn: str) -> List[str]:
    """Generate suffix compact keys for hyphen-delimited tokens (for SQL pre-filtering only)."""
    tokens = [t for t in norm_pn.split("-") if t]
    candidates: List[str] = []
    for idx in range(1, len(tokens)):
        suffix = "-".join(tokens[idx:])
        compact = build_part_number_compact_key(suffix)
        if compact:
            candidates.append(compact)
    return candidates


def _to_part_summary(part: Part) -> CanonicalPartSummary:
    return CanonicalPartSummary(
        id=part.id,
        canonical_part_number=part.canonical_part_number,
        name=part.name,
        category=part.category,
        manufacturer=part.manufacturer,
        description=part.description,
        specs=part.specs if isinstance(part.specs, dict) else {},
        aliases=sorted(a.alias_part_number for a in part.aliases),
        is_synthetic=part.is_synthetic,
    )


def _to_inventory_listing(
    inv: Inventory,
    org: Organization,
    caller_org_id: Optional[UUID],
) -> MatchedInventoryListing:
    return MatchedInventoryListing(
        inventory_id=inv.id,
        organization=OrganizationPublic.model_validate(org),
        part_id=inv.part_id,
        original_part_number=inv.original_part_number,
        original_name=inv.original_name,
        condition=inv.condition,
        available_quantity=inv.available_quantity,
        reserved_quantity=inv.reserved_quantity,
        free_quantity=inv.free_quantity,
        unit_price=inv.unit_price,
        currency=inv.currency,
        verification_status=inv.verification_status,
        last_verified_at=inv.last_verified_at,
        is_synthetic=inv.is_synthetic,
        is_own_organization=(caller_org_id is not None and inv.organization_id == caller_org_id),
    )


def _match_canonical_tier(
    db: Session,
    norm_pn: str,
    norm_mfg: Optional[str],
) -> Dict[UUID, Tuple[Part, str, str, str]]:
    """Tier 1: Exact canonical part-number matching."""
    compact = build_part_number_compact_key(norm_pn)
    if not compact:
        return {}

    matched: Dict[UUID, Tuple[Part, str, str, str]] = {}
    for part in repository.fetch_parts_by_compact_candidates(db, [compact]):
        part_norm = normalize_part_number(part.canonical_part_number)
        if part_norm != norm_pn:
            continue
        if not _manufacturer_matches(part.manufacturer, norm_mfg):
            continue
        mfg_note = (
            f" with matching manufacturer '{part.manufacturer}'"
            if norm_mfg and part.manufacturer
            else ""
        )
        explanation = (
            f"Exact canonical part-number match on '{part.canonical_part_number}' "
            f"(normalized '{part_norm}'){mfg_note}."
        )
        matched[part.id] = (part, part.canonical_part_number, part_norm, explanation)
    return matched


def _match_alias_tier(
    db: Session,
    norm_pn: str,
    norm_mfg: Optional[str],
) -> Dict[UUID, Tuple[Part, str, str, str]]:
    """Tier 2: Exact registered alias matching."""
    compact = build_part_number_compact_key(norm_pn)
    if not compact:
        return {}

    matched: Dict[UUID, Tuple[Part, str, str, str]] = {}
    for alias in repository.fetch_aliases_by_compact_candidates(db, [compact]):
        alias_norm = normalize_alias_part_number(alias.alias_part_number)
        if alias_norm != norm_pn:
            continue
        part = alias.part
        if part is None:
            continue
        if not _manufacturer_matches(part.manufacturer, norm_mfg):
            continue
        if part.id not in matched:
            mfg_note = (
                f" for manufacturer '{part.manufacturer}'"
                if norm_mfg and part.manufacturer
                else ""
            )
            explanation = (
                f"Exact registered alias match '{alias.alias_part_number}' "
                f"(normalized '{alias_norm}') resolving to canonical part "
                f"'{part.canonical_part_number}'{mfg_note}."
            )
            matched[part.id] = (part, alias.alias_part_number, alias_norm, explanation)
    return matched


def _match_manufacturer_qualified_tier(
    db: Session,
    norm_pn: str,
    norm_mfg: Optional[str],
) -> Dict[UUID, Tuple[Part, str, str, str]]:
    """Tier 3: Explicit manufacturer-qualified matching (never guesses prefixes)."""
    candidate_compacts: List[str] = []
    if norm_mfg is not None:
        stripped_with_filter = strip_manufacturer_prefix(norm_pn, norm_mfg)
        if stripped_with_filter and stripped_with_filter != norm_pn:
            compact = build_part_number_compact_key(stripped_with_filter)
            if compact:
                candidate_compacts.append(compact)
        prefixed_with_filter = build_part_number_compact_key(f"{norm_mfg}-{norm_pn}")
        if prefixed_with_filter:
            candidate_compacts.append(prefixed_with_filter)
        full_compact = build_part_number_compact_key(norm_pn)
        if full_compact:
            candidate_compacts.append(full_compact)
    else:
        candidate_compacts.extend(_extract_suffix_compact_candidates(norm_pn))

    candidate_compacts = list(dict.fromkeys(candidate_compacts))
    if not candidate_compacts:
        return {}

    matched: Dict[UUID, Tuple[Part, str, str, str]] = {}

    for part in repository.fetch_manufacturer_parts_by_compact_candidates(db, candidate_compacts):
        if not _manufacturer_matches(part.manufacturer, norm_mfg):
            continue
        part_norm = normalize_part_number(part.canonical_part_number)
        if part_norm is None:
            continue

        query_stripped = strip_manufacturer_prefix(norm_pn, part.manufacturer)
        part_stripped = strip_manufacturer_prefix(part_norm, part.manufacturer)

        is_prefix_match = (
            (query_stripped != norm_pn and query_stripped == part_norm)
            or (norm_mfg is not None and part_stripped != part_norm and part_stripped == norm_pn)
        )
        if not is_prefix_match:
            continue

        explanation = (
            f"Manufacturer-qualified exact match for '{part.manufacturer}' on canonical part "
            f"'{part.canonical_part_number}' (normalized base '{part_stripped}')."
        )
        matched[part.id] = (part, part.canonical_part_number, part_norm, explanation)

    for alias in repository.fetch_manufacturer_aliases_by_compact_candidates(db, candidate_compacts):
        part = alias.part
        if part is None or not _manufacturer_matches(part.manufacturer, norm_mfg):
            continue
        alias_norm = normalize_alias_part_number(alias.alias_part_number)
        if alias_norm is None:
            continue

        query_stripped = strip_manufacturer_prefix(norm_pn, part.manufacturer)
        alias_stripped = strip_manufacturer_prefix(alias_norm, part.manufacturer)

        is_prefix_match = (
            (query_stripped != norm_pn and query_stripped == alias_norm)
            or (norm_mfg is not None and alias_stripped != alias_norm and alias_stripped == norm_pn)
        )
        if not is_prefix_match:
            continue

        if part.id not in matched:
            explanation = (
                f"Manufacturer-qualified exact alias match '{alias.alias_part_number}' for "
                f"'{part.manufacturer}' resolving to canonical part '{part.canonical_part_number}'."
            )
            matched[part.id] = (part, alias.alias_part_number, alias_norm, explanation)

    return matched


def find_exact_part_matches(
    db: Session,
    part_number: Any,
    *,
    manufacturer: Any = None,
    caller_org_id: Optional[UUID] = None,
    in_stock_only: bool = True,
    include_own_unverified: bool = False,
) -> ExactPartSearchResult:
    """Find canonical parts and verified inventory using strict exact-identifier priority.

    Priority order:
    1. Exact canonical part number (`CANONICAL_PART_NUMBER`)
    2. Exact registered alias (`REGISTERED_ALIAS`)
    3. Exact manufacturer-qualified identifier (`MANUFACTURER_QUALIFIED`)

    Partial/substring matches are never treated as exact. Multiple distinct canonical parts
    matching at the winning priority tier are surfaced as `AMBIGUOUS` rather than picking one.
    """
    raw_query = part_number if isinstance(part_number, str) else None
    norm_pn = normalize_part_number(part_number)
    norm_mfg = normalize_manufacturer(manufacturer)

    if norm_pn is None:
        return ExactPartSearchResult(
            query_original=raw_query,
            query_normalized=None,
            manufacturer_filter_normalized=norm_mfg,
            match_type=ExactMatchType.NONE,
            is_ambiguous=False,
            explanation="Empty or invalid part number provided; no exact match performed.",
            matches=[],
        )

    winning_tier: ExactMatchType = ExactMatchType.NONE
    tier_hits: Dict[UUID, Tuple[Part, str, str, str]] = {}

    for tier, matcher in (
        (ExactMatchType.CANONICAL_PART_NUMBER, _match_canonical_tier),
        (ExactMatchType.REGISTERED_ALIAS, _match_alias_tier),
        (ExactMatchType.MANUFACTURER_QUALIFIED, _match_manufacturer_qualified_tier),
    ):
        hits = matcher(db, norm_pn, norm_mfg)
        if hits:
            winning_tier = tier
            tier_hits = hits
            break

    if not tier_hits:
        mfg_suffix = f" and manufacturer '{norm_mfg}'" if norm_mfg else ""
        return ExactPartSearchResult(
            query_original=raw_query,
            query_normalized=norm_pn,
            manufacturer_filter_normalized=norm_mfg,
            match_type=ExactMatchType.NONE,
            is_ambiguous=False,
            explanation=f"No exact canonical, alias, or manufacturer-qualified match found for '{norm_pn}'{mfg_suffix}.",
            matches=[],
        )

    visible_rows = repository.fetch_visible_inventory_for_parts(
        db,
        tier_hits.keys(),
        caller_org_id=caller_org_id,
        in_stock_only=in_stock_only,
        include_own_unverified=include_own_unverified,
    )
    listings_by_part: Dict[UUID, List[MatchedInventoryListing]] = {pid: [] for pid in tier_hits}
    for inv, org in visible_rows:
        listings_by_part[inv.part_id].append(_to_inventory_listing(inv, org, caller_org_id))

    candidates: List[ExactMatchCandidate] = []
    for part_id in sorted(tier_hits.keys(), key=lambda pid: tier_hits[pid][0].canonical_part_number):
        part, matched_val, norm_matched_val, explanation = tier_hits[part_id]
        part_listings = listings_by_part.get(part_id, [])
        candidates.append(
            ExactMatchCandidate(
                part=_to_part_summary(part),
                match_type=winning_tier,
                matched_value=matched_val,
                normalized_matched_value=norm_matched_val,
                explanation=explanation,
                inventory_listings=part_listings,
                total_free_quantity=sum(item.free_quantity for item in part_listings),
            )
        )

    is_ambiguous = len(candidates) > 1
    top_match_type = ExactMatchType.AMBIGUOUS if is_ambiguous else winning_tier
    summary_explanation = (
        f"Ambiguous exact match: {len(candidates)} distinct canonical parts matched '{norm_pn}' "
        f"at priority tier {winning_tier.value}; manual disambiguation required."
        if is_ambiguous
        else candidates[0].explanation
    )

    return ExactPartSearchResult(
        query_original=raw_query,
        query_normalized=norm_pn,
        manufacturer_filter_normalized=norm_mfg,
        match_type=top_match_type,
        is_ambiguous=is_ambiguous,
        explanation=summary_explanation,
        matches=candidates,
    )


def _compute_text_relevance(
    row: repository.TextCandidateRow,
    tier: SearchMatchTier,
    config: SearchConfig,
) -> float:
    """Compute a simple bounded text relevance score for Checkpoint 4.4 ordering."""
    if tier == SearchMatchTier.FULL_TEXT:
        score = (
            row.fts_rank * config.fts_weight
            + row.manufacturer_similarity * config.manufacturer_weight
            + row.alias_similarity * config.alias_weight
        )
        return round(score, 4)

    score = (
        row.name_similarity * config.name_similarity_weight
        + row.part_number_similarity * config.part_number_similarity_weight
        + row.manufacturer_similarity * config.manufacturer_weight
        + row.alias_similarity * config.alias_weight
        + row.description_similarity * config.description_weight
    )
    return round(score, 4)


def _build_text_explanation(tier: SearchMatchTier, row: repository.TextCandidateRow) -> str:
    fields_desc = ", ".join(row.matched_fields) if row.matched_fields else "text index"
    if tier == SearchMatchTier.FULL_TEXT:
        return (
            f"Full-text match on '{row.part.canonical_part_number}' "
            f"(matched fields: {fields_desc}; fts_rank={row.fts_rank:.3f})."
        )
    best_sim = max(
        row.name_similarity,
        row.part_number_similarity,
        row.manufacturer_similarity,
        row.description_similarity,
        row.alias_similarity,
    )
    return (
        f"Fuzzy trigram match on '{row.part.canonical_part_number}' "
        f"(matched fields: {fields_desc}; max_similarity={best_sim:.3f})."
    )


def _exact_type_to_search_tier(match_type: ExactMatchType) -> SearchMatchTier:
    if match_type == ExactMatchType.REGISTERED_ALIAS:
        return SearchMatchTier.REGISTERED_ALIAS
    if match_type == ExactMatchType.MANUFACTURER_QUALIFIED:
        return SearchMatchTier.MANUFACTURER_QUALIFIED
    return SearchMatchTier.CANONICAL_PART_NUMBER


def search_parts(
    db: Session,
    query: Any,
    *,
    manufacturer: Any = None,
    category: Optional[str] = None,
    caller_org_id: Optional[UUID] = None,
    in_stock_only: bool = True,
    include_own_unverified: bool = False,
    only_with_stock: bool = False,
    page: int = 1,
    page_size: int = 20,
    config: Optional[SearchConfig] = None,
    ranking_config: Optional[RankingConfig] = None,
    target_part: Optional[Part] = None,
    target_specs: Optional[ExtractedTechnicalSpecs] = None,
    exclude_incompatible: bool = False,
    reference_time: Optional[datetime] = None,
) -> PartSearchResponse:
    """Execute unified part discovery combining exact, full-text, and fuzzy matching.

    Priority order:
    1. Exact canonical part-number match
    2. Exact registered alias match
    3. Explicit manufacturer-qualified exact match
    4. Full-text search (PostgreSQL tsvector / SQLite token fallback)
    5. Fuzzy trigram search (PostgreSQL pg_trgm / SQLite trigram fallback)

    Results are deduplicated by canonical `Part.id`, with exact matches always ranked above
    full-text and fuzzy results.
    """
    cfg = config or SearchConfig()
    safe_page = max(1, page)
    safe_page_size = max(1, min(page_size, 100))

    raw_query = query if isinstance(query, str) else None
    norm_query = normalize_search_query(query)
    norm_pn = normalize_part_number(query)
    norm_mfg = normalize_manufacturer(manufacturer)
    clean_category = category.strip() if isinstance(category, str) and category.strip() else None
    dialect = repository.get_dialect_name(db)

    if norm_query is None and norm_pn is None:
        return PartSearchResponse(
            query_original=raw_query,
            query_normalized=None,
            manufacturer_filter_normalized=norm_mfg,
            category_filter=clean_category,
            exact_match_found=False,
            dialect_used=dialect,
            items=[],
            total=0,
            page=safe_page,
            page_size=safe_page_size,
        )

    seen_part_ids: Set[UUID] = set()
    ordered_entries: List[Tuple[CanonicalPartSummary, SearchMatchTier, float, TextMatchSignal, str]] = []

    # 1–3. Authoritative exact matching (never overridden by fuzzy)
    exact_res = find_exact_part_matches(
        db,
        query,
        manufacturer=manufacturer,
        caller_org_id=caller_org_id,
        in_stock_only=in_stock_only,
        include_own_unverified=include_own_unverified,
    )
    for exact_candidate in exact_res.matches:
        if clean_category and exact_candidate.part.category.lower() != clean_category.lower():
            continue
        seen_part_ids.add(exact_candidate.part.id)
        tier = _exact_type_to_search_tier(exact_candidate.match_type)
        ordered_entries.append(
            (
                exact_candidate.part,
                tier,
                1.0,
                TextMatchSignal(matched_fields=[tier.value.lower()]),
                exact_candidate.explanation,
            )
        )

    exact_match_found = len(ordered_entries) > 0
    is_pg = dialect == "postgresql"

    # 4. Full-text search
    if cfg.enable_fts and norm_query is not None:
        if is_pg:
            fts_rows = repository.fetch_full_text_candidates_pg(
                db,
                norm_query,
                exclude_part_ids=seen_part_ids,
                category=clean_category,
                norm_mfg=norm_mfg,
                limit=cfg.max_fts_candidates,
            )
        else:
            tokens = tokenize_search_query(norm_query)
            fts_rows = repository.fetch_full_text_candidates_sqlite(
                db,
                tokens,
                exclude_part_ids=seen_part_ids,
                category=clean_category,
                norm_mfg=norm_mfg,
                limit=cfg.max_fts_candidates,
            )

        scored_fts: List[Tuple[repository.TextCandidateRow, float]] = [
            (row, _compute_text_relevance(row, SearchMatchTier.FULL_TEXT, cfg))
            for row in fts_rows
            if row.part.id not in seen_part_ids
        ]
        scored_fts.sort(key=lambda pair: (-pair[1], pair[0].part.canonical_part_number))

        for row, score in scored_fts:
            if row.part.id in seen_part_ids:
                continue
            seen_part_ids.add(row.part.id)
            ordered_entries.append(
                (
                    _to_part_summary(row.part),
                    SearchMatchTier.FULL_TEXT,
                    score,
                    TextMatchSignal(
                        fts_rank=round(row.fts_rank, 4),
                        manufacturer_similarity=round(row.manufacturer_similarity, 4),
                        alias_similarity=round(row.alias_similarity, 4),
                        matched_fields=list(row.matched_fields),
                    ),
                    _build_text_explanation(SearchMatchTier.FULL_TEXT, row),
                )
            )

    # 5. Fuzzy trigram search
    if cfg.enable_fuzzy and norm_query is not None:
        pn_query = norm_pn or norm_query
        if is_pg:
            fuzzy_rows = repository.fetch_fuzzy_candidates_pg(
                db,
                norm_query,
                pn_query,
                trigram_threshold=cfg.trigram_threshold,
                word_similarity_threshold=cfg.word_similarity_threshold,
                exclude_part_ids=seen_part_ids,
                category=clean_category,
                norm_mfg=norm_mfg,
                limit=cfg.max_fuzzy_candidates,
            )
        else:
            fuzzy_rows = repository.fetch_fuzzy_candidates_sqlite(
                db,
                norm_query,
                pn_query,
                trigram_threshold=cfg.trigram_threshold,
                word_similarity_threshold=cfg.word_similarity_threshold,
                exclude_part_ids=seen_part_ids,
                category=clean_category,
                norm_mfg=norm_mfg,
                limit=cfg.max_fuzzy_candidates,
            )

        scored_fuzzy: List[Tuple[repository.TextCandidateRow, float]] = []
        for row in fuzzy_rows:
            if row.part.id in seen_part_ids:
                continue
            best_signal = max(
                row.name_similarity,
                row.part_number_similarity,
                row.manufacturer_similarity,
                row.description_similarity,
                row.alias_similarity,
            )
            if best_signal < cfg.min_fuzzy_score:
                continue
            score = _compute_text_relevance(row, SearchMatchTier.FUZZY, cfg)
            scored_fuzzy.append((row, score))

        scored_fuzzy.sort(key=lambda pair: (-pair[1], pair[0].part.canonical_part_number))

        for row, score in scored_fuzzy:
            if row.part.id in seen_part_ids:
                continue
            seen_part_ids.add(row.part.id)
            ordered_entries.append(
                (
                    _to_part_summary(row.part),
                    SearchMatchTier.FUZZY,
                    score,
                    TextMatchSignal(
                        name_similarity=round(row.name_similarity, 4),
                        part_number_similarity=round(row.part_number_similarity, 4),
                        manufacturer_similarity=round(row.manufacturer_similarity, 4),
                        description_similarity=round(row.description_similarity, 4),
                        alias_similarity=round(row.alias_similarity, 4),
                        matched_fields=list(row.matched_fields),
                    ),
                    _build_text_explanation(SearchMatchTier.FUZZY, row),
                )
            )

    # Single batched visible inventory query across bounded candidates (zero N+1 queries)
    listings_by_part: Dict[UUID, List[MatchedInventoryListing]] = {}
    if ordered_entries:
        all_part_ids = [entry[0].id for entry in ordered_entries]
        visible_rows = repository.fetch_visible_inventory_for_parts(
            db,
            all_part_ids,
            caller_org_id=caller_org_id,
            in_stock_only=True if only_with_stock else in_stock_only,
            include_own_unverified=include_own_unverified,
        )
        for inv, org in visible_rows:
            listings_by_part.setdefault(inv.part_id, []).append(
                _to_inventory_listing(inv, org, caller_org_id)
            )
        if only_with_stock:
            ordered_entries = [entry for entry in ordered_entries if listings_by_part.get(entry[0].id)]

    # Prepare target / query specs once for explainable compatibility + ranking
    effective_target_specs = target_specs
    effective_target_category = clean_category
    if effective_target_specs is None and target_part is not None:
        effective_target_specs = extract_technical_attributes(
            name=target_part.name,
            description=target_part.description,
            canonical_part_number=target_part.canonical_part_number,
            manufacturer=target_part.manufacturer,
            category=target_part.category,
            specs=target_part.specs if isinstance(target_part.specs, dict) else None,
        )
        effective_target_category = target_part.category

    query_specs = (
        extract_technical_attributes(
            name=norm_query,
            manufacturer=norm_mfg,
            category=clean_category,
        )
        if norm_query is not None
        else None
    )

    candidate_inputs = [
        SearchCandidateInput(
            part=part_summary,
            match_tier=tier,
            text_signals=signals,
            retrieval_explanation=explanation,
            inventory_listings=listings_by_part.get(part_summary.id, []),
            same_target_identity=bool(target_part is not None and part_summary.id == target_part.id),
        )
        for part_summary, tier, _raw_score, signals, explanation in ordered_entries
    ]

    ranked_items = rank_search_candidates(
        candidate_inputs,
        norm_mfg_filter=norm_mfg,
        query_specs=query_specs,
        query_category=clean_category,
        explicit_target_specs=effective_target_specs,
        explicit_target_category=effective_target_category,
        ranking_config=ranking_config,
        exclude_incompatible=exclude_incompatible,
        reference_time=reference_time,
    )

    total = len(ranked_items)
    offset = (safe_page - 1) * safe_page_size
    items = ranked_items[offset : offset + safe_page_size]

    return PartSearchResponse(
        query_original=raw_query,
        query_normalized=norm_query,
        manufacturer_filter_normalized=norm_mfg,
        category_filter=clean_category,
        exact_match_found=exact_match_found,
        dialect_used=dialect,
        items=items,
        total=total,
        page=safe_page,
        page_size=safe_page_size,
    )


def search_parts_for_api(
    db: Session,
    payload: PartSearchRequest,
    caller: CallerContext,
) -> PartSearchResponse:
    """Resolve authenticated target context and execute explainable hybrid search."""
    target_part: Optional[Part] = None
    explicit_target_specs: Optional[ExtractedTechnicalSpecs] = None

    if payload.target_part_id is not None:
        parts_map = repository.fetch_parts_by_ids(db, [payload.target_part_id])
        target_part = parts_map.get(payload.target_part_id)
        if target_part is None:
            raise not_found(
                "TARGET_PART_NOT_FOUND",
                f"Target part '{payload.target_part_id}' was not found.",
            )
    elif payload.target_specs is not None:
        explicit_target_specs = extract_technical_attributes(
            category=payload.category,
            manufacturer=payload.manufacturer,
            specs=payload.target_specs,
        )

    return search_parts(
        db,
        payload.query,
        manufacturer=payload.manufacturer,
        category=payload.category,
        caller_org_id=caller.organization_id,
        in_stock_only=True,
        include_own_unverified=False,
        only_with_stock=payload.in_stock_only,
        page=payload.page,
        page_size=payload.page_size,
        target_part=target_part,
        target_specs=explicit_target_specs,
        exclude_incompatible=payload.exclude_incompatible,
    )


def compare_parts_for_api(
    db: Session,
    payload: PartCompareRequest,
) -> PartCompareResponse:
    """Compare a target canonical part against candidate canonical parts safely."""
    all_ids = [payload.target_part_id, *payload.candidate_part_ids]
    parts_map = repository.fetch_parts_by_ids(db, all_ids)

    target_part = parts_map.get(payload.target_part_id)
    if target_part is None:
        raise not_found(
            "TARGET_PART_NOT_FOUND",
            f"Target part '{payload.target_part_id}' was not found.",
        )

    comparisons: List[PartComparisonItem] = []
    seen_candidates: Set[UUID] = set()
    for candidate_id in payload.candidate_part_ids:
        if candidate_id in seen_candidates:
            continue
        seen_candidates.add(candidate_id)
        candidate_part = parts_map.get(candidate_id)
        if candidate_part is None:
            raise not_found(
                "CANDIDATE_PART_NOT_FOUND",
                f"Candidate part '{candidate_id}' was not found.",
            )
        comparisons.append(
            PartComparisonItem(
                candidate_part=_to_part_summary(candidate_part),
                compatibility=compare_parts(target_part, candidate_part),
            )
        )

    return PartCompareResponse(
        target_part=_to_part_summary(target_part),
        comparisons=comparisons,
    )
