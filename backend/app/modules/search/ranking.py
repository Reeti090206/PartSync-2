"""Explainable, configurable multi-signal ranking for PartSync hybrid search.

Ranking priority invariants:
1. Authoritative exact identifier matches (``CANONICAL_PART_NUMBER`` >
   ``REGISTERED_ALIAS`` > ``MANUFACTURER_QUALIFIED``) ALWAYS rank above FTS/fuzzy
   results (unless disqualified by an explicit ``INCOMPATIBLE`` technical conflict).
2. ``INCOMPATIBLE`` candidates ALWAYS rank strictly below valid exact,
   potential-alternative, and related candidates and are flagged
   ``is_valid_alternative = False`` regardless of textual similarity or stock.
3. Relevance scores are deterministic weighted ranking metrics bounded to
   ``[0.0, 1.0]`` and MUST NOT be interpreted as probabilities of technical
   interchangeability.
4. Search relevance, technical compatibility, stock availability, distance, price,
   and delivery remain separated dimensions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple
from uuid import UUID

from app.modules.compatibility.schemas import (
    CompatibilityClassification,
    CompatibilityResult,
    ConflictSeverity,
)
from app.modules.compatibility.service import classify_compatibility
from app.modules.normalization.attributes import (
    ExtractedTechnicalSpecs,
    extract_technical_attributes,
)
from app.modules.normalization.rules import normalize_manufacturer
from app.modules.search.schemas import (
    CanonicalPartSummary,
    MatchedInventoryListing,
    PartSearchItem,
    RankingConfig,
    RankSignalContribution,
    SearchMatchTier,
    SearchRankingBreakdown,
    SeparatedSearchDimensions,
    StockAvailabilitySummary,
    TextMatchSignal,
)

_TIER_EXACT_FACTOR: Dict[SearchMatchTier, str] = {
    SearchMatchTier.CANONICAL_PART_NUMBER: "canonical_exact_factor",
    SearchMatchTier.REGISTERED_ALIAS: "alias_exact_factor",
    SearchMatchTier.MANUFACTURER_QUALIFIED: "manufacturer_qualified_exact_factor",
}

_TIER_PRIORITY_RANK: Dict[SearchMatchTier, int] = {
    SearchMatchTier.CANONICAL_PART_NUMBER: 1,
    SearchMatchTier.REGISTERED_ALIAS: 2,
    SearchMatchTier.MANUFACTURER_QUALIFIED: 3,
    SearchMatchTier.FULL_TEXT: 4,
    SearchMatchTier.FUZZY: 5,
}

_COMPATIBILITY_RAW_SCORE: Dict[CompatibilityClassification, float] = {
    CompatibilityClassification.EXACT: 1.0,
    CompatibilityClassification.POTENTIAL_ALTERNATIVE: 0.70,
    CompatibilityClassification.RELATED: 0.30,
    CompatibilityClassification.INCOMPATIBLE: 0.0,
}

_COMPAT_SORT_ORDER: Dict[CompatibilityClassification, int] = {
    CompatibilityClassification.EXACT: 0,
    CompatibilityClassification.POTENTIAL_ALTERNATIVE: 1,
    CompatibilityClassification.RELATED: 2,
    CompatibilityClassification.INCOMPATIBLE: 3,
}


@dataclass(frozen=True)
class SearchCandidateInput:
    """Intermediate candidate bundle passed from retrieval into explainable ranking."""

    part: CanonicalPartSummary
    match_tier: SearchMatchTier
    text_signals: TextMatchSignal
    retrieval_explanation: str
    inventory_listings: List[MatchedInventoryListing]
    same_target_identity: bool = False


def _has_technical_attributes(specs: ExtractedTechnicalSpecs) -> bool:
    return any(
        (
            specs.bore_mm is not None,
            specs.od_mm is not None,
            specs.length_mm is not None,
            specs.width_mm is not None,
            specs.height_mm is not None,
            specs.thickness_mm is not None,
            specs.voltage_v is not None,
            specs.power_w is not None,
            specs.current_a is not None,
            specs.frequency_hz is not None,
            specs.material is not None,
            specs.thread_size is not None,
            specs.thread_pitch_mm is not None,
            specs.thread_spec is not None,
            specs.bearing_type is not None,
            specs.seal_type is not None,
            bool(specs.additional_specs.get("voltage_type")),
            bool(specs.additional_specs.get("poles") is not None),
            bool(specs.additional_specs.get("pressure_bar") is not None),
            bool(specs.additional_specs.get("speed_rpm") is not None),
            bool(specs.additional_specs.get("voltage_range_v")),
            bool(specs.additional_specs.get("frequencies_hz")),
        )
    )


def _evaluate_candidate_compatibility(
    candidate_part: CanonicalPartSummary,
    match_tier: SearchMatchTier,
    *,
    explicit_target_specs: Optional[ExtractedTechnicalSpecs],
    explicit_target_category: Optional[str],
    query_specs: Optional[ExtractedTechnicalSpecs],
    query_category: Optional[str],
    text_similarity: float,
    same_target_identity: bool,
) -> Tuple[CompatibilityClassification, bool, bool, float, List[str], List[str], List[str]]:
    """Evaluate compatibility independently of text similarity.

    Returns:
        (classification, is_valid_alternative, requires_validation,
         tech_attr_similarity, matching_notes, negative_notes, missing_specs)
    """
    candidate_specs = extract_technical_attributes(
        name=candidate_part.name,
        description=candidate_part.description,
        canonical_part_number=candidate_part.canonical_part_number,
        manufacturer=candidate_part.manufacturer,
        category=candidate_part.category,
        specs=candidate_part.specs,
    )

    is_exact_identifier_tier = match_tier in _TIER_EXACT_FACTOR

    if explicit_target_specs is not None:
        compat: CompatibilityResult = classify_compatibility(
            explicit_target_specs,
            candidate_specs,
            target_category=explicit_target_category,
            candidate_category=candidate_part.category,
            same_canonical_identity=same_target_identity,
            text_similarity=text_similarity,
        )
        classification = compat.classification
        requires_validation = compat.requires_engineering_validation
        is_valid_alternative = classification in (
            CompatibilityClassification.EXACT,
            CompatibilityClassification.POTENTIAL_ALTERNATIVE,
        )
        tech_similarity = _compute_attribute_similarity_ratio(compat)
        matching_notes = _format_compat_matches(compat)
        negative_notes = _format_compat_negatives(compat)
        missing_specs = _format_missing_specs(compat)
        return (
            classification,
            is_valid_alternative,
            requires_validation,
            tech_similarity,
            matching_notes,
            negative_notes,
            missing_specs,
        )

    # Query-only lookup path (no explicit target Part provided)
    has_query_tech = query_specs is not None and _has_technical_attributes(query_specs)

    if is_exact_identifier_tier:
        if has_query_tech and query_specs is not None:
            compat = classify_compatibility(
                query_specs,
                candidate_specs,
                target_category=query_category,
                candidate_category=candidate_part.category,
                same_canonical_identity=True,
                text_similarity=text_similarity,
            )
            if compat.classification == CompatibilityClassification.INCOMPATIBLE:
                return (
                    CompatibilityClassification.INCOMPATIBLE,
                    False,
                    True,
                    0.0,
                    _format_compat_matches(compat),
                    _format_compat_negatives(compat),
                    _format_missing_specs(compat),
                )
            # An exact part-number lookup often omits full dimensions in the search box;
            # keep EXACT if zero conflicts occurred against any attributes the user did type.
            if not compat.conflicting_attributes and not compat.ambiguous_attributes:
                return (
                    CompatibilityClassification.EXACT,
                    True,
                    False,
                    1.0 if compat.matching_attributes else 0.0,
                    _format_compat_matches(compat) or ["Exact identifier match"],
                    [],
                    [],
                )
            return (
                compat.classification,
                compat.classification == CompatibilityClassification.POTENTIAL_ALTERNATIVE,
                compat.requires_engineering_validation,
                _compute_attribute_similarity_ratio(compat),
                _format_compat_matches(compat),
                _format_compat_negatives(compat),
                _format_missing_specs(compat),
            )

        return (
            CompatibilityClassification.EXACT,
            True,
            False,
            0.0,
            ["Exact canonical/alias/manufacturer-qualified identifier match"],
            [],
            [],
        )

    if has_query_tech and query_specs is not None:
        compat = classify_compatibility(
            query_specs,
            candidate_specs,
            target_category=query_category,
            candidate_category=candidate_part.category,
            same_canonical_identity=False,
            text_similarity=text_similarity,
        )
        is_valid = compat.classification in (
            CompatibilityClassification.EXACT,
            CompatibilityClassification.POTENTIAL_ALTERNATIVE,
        )
        return (
            compat.classification,
            is_valid,
            compat.requires_engineering_validation,
            _compute_attribute_similarity_ratio(compat),
            _format_compat_matches(compat),
            _format_compat_negatives(compat),
            _format_missing_specs(compat),
        )

    # Pure text/manufacturer query with no technical attributes to check
    return (
        CompatibilityClassification.RELATED,
        False,
        True,
        0.0,
        [],
        [],
        ["No technical attributes specified in query or target part; compatibility unverified."],
    )


def _compute_attribute_similarity_ratio(compat: CompatibilityResult) -> float:
    if compat.classification == CompatibilityClassification.INCOMPATIBLE:
        return 0.0
    matched = len(compat.matching_attributes)
    if matched == 0:
        return 0.0
    candidate_missing = sum(
        1 for m in compat.missing_attributes if m.missing_on == "CANDIDATE"
    )
    warnings = sum(
        1 for c in compat.conflicting_attributes if c.severity == ConflictSeverity.WARNING
    )
    denom = matched + 0.5 * candidate_missing + warnings
    return round(min(1.0, matched / max(denom, 1.0)), 4)


def _format_compat_matches(compat: CompatibilityResult) -> List[str]:
    if not compat.matching_attributes:
        return []
    names = ", ".join(m.attribute for m in compat.matching_attributes)
    return [f"{len(compat.matching_attributes)} technical attribute(s) matched: {names}"]


def _format_compat_negatives(compat: CompatibilityResult) -> List[str]:
    negatives: List[str] = []
    for conflict in compat.conflicting_attributes:
        prefix = "CRITICAL conflict" if conflict.severity == ConflictSeverity.CRITICAL else "Warning"
        negatives.append(f"{prefix} on {conflict.attribute}: {conflict.reason}")
    for ambig in compat.ambiguous_attributes:
        negatives.append(f"Ambiguous specification ({ambig.side}): {ambig.reason}")
    return negatives


def _format_missing_specs(compat: CompatibilityResult) -> List[str]:
    return [
        f"{m.attribute} (missing on {m.missing_on.lower()}, {m.importance.lower()})"
        for m in compat.missing_attributes
    ]


def _compute_stock_signals(
    listings: Sequence[MatchedInventoryListing],
    cfg: RankingConfig,
    reference_time: datetime,
) -> Tuple[float, float, StockAvailabilitySummary, Optional[Decimal], Optional[str], Optional[str]]:
    """Compute bounded availability and freshness signals without fabricating price/distance."""
    total_free = sum(item.free_quantity for item in listings)
    listing_count = len(listings)
    in_stock = total_free > 0

    stocked_listings = [item for item in listings if item.free_quantity > 0]
    fresh_pool = stocked_listings if stocked_listings else list(listings)

    most_recent: Optional[datetime] = None
    for item in fresh_pool:
        ts = item.last_verified_at
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if most_recent is None or ts > most_recent:
            most_recent = ts

    if total_free <= 0:
        avail_raw = 0.0
        fresh_raw = 0.0
        freshness_status = "NO_STOCK" if listing_count == 0 else "OUT_OF_STOCK"
        fresh_negative: Optional[str] = "No verified free stock currently available"
    else:
        avail_raw = min(
            1.0,
            math.log1p(total_free) / math.log1p(max(1, cfg.availability_saturation_qty)),
        )
        if most_recent is None:
            fresh_raw = 0.0
            freshness_status = "UNKNOWN"
            fresh_negative = "Inventory verification timestamp unavailable"
        else:
            ref_utc = (
                reference_time.replace(tzinfo=timezone.utc)
                if reference_time.tzinfo is None
                else reference_time
            )
            age_days = max(0.0, (ref_utc - most_recent).total_seconds() / 86400.0)
            if age_days <= cfg.freshness_full_days:
                fresh_raw = 1.0
                freshness_status = "FRESH"
                fresh_negative = None
            elif age_days >= cfg.freshness_stale_days:
                fresh_raw = 0.1
                freshness_status = "STALE"
                fresh_negative = f"Latest inventory verification is {int(age_days)} days old (stale)"
            else:
                span = max(0.1, cfg.freshness_stale_days - cfg.freshness_full_days)
                ratio = (age_days - cfg.freshness_full_days) / span
                fresh_raw = round(1.0 - 0.9 * ratio, 4)
                freshness_status = "AGING"
                fresh_negative = None

    # Only report unit_price when visible stocked listings agree on a single non-null price & currency.
    priced_pairs = {
        (item.unit_price, item.currency)
        for item in fresh_pool
        if item.unit_price is not None
    }
    uniform_price: Optional[Decimal] = None
    uniform_currency: Optional[str] = None
    if len(priced_pairs) == 1:
        uniform_price, uniform_currency = next(iter(priced_pairs))

    summary = StockAvailabilitySummary(
        total_free_quantity=total_free,
        listing_count=listing_count,
        in_stock=in_stock,
        most_recent_verified_at=most_recent,
        freshness_status=freshness_status,
    )
    return (
        round(avail_raw, 4),
        round(fresh_raw, 4),
        summary,
        uniform_price,
        uniform_currency,
        fresh_negative,
    )


def _compute_manufacturer_signal(
    candidate_part: CanonicalPartSummary,
    text_signals: TextMatchSignal,
    norm_mfg_filter: Optional[str],
    query_specs: Optional[ExtractedTechnicalSpecs],
    explicit_target_specs: Optional[ExtractedTechnicalSpecs],
) -> Tuple[float, Optional[str], Optional[str]]:
    """Return (raw_signal, positive_note, negative_note)."""
    part_mfg = normalize_manufacturer(candidate_part.manufacturer)
    expected_mfg = (
        norm_mfg_filter
        or (explicit_target_specs.manufacturer if explicit_target_specs else None)
        or (query_specs.manufacturer if query_specs else None)
    )

    if expected_mfg is not None:
        if part_mfg == expected_mfg:
            return 1.0, f"Manufacturer matches '{expected_mfg}'", None
        if text_signals.manufacturer_similarity > 0.0:
            return (
                round(text_signals.manufacturer_similarity, 4),
                f"Approximate manufacturer match ({candidate_part.manufacturer})",
                None,
            )
        if part_mfg is not None:
            return 0.0, None, f"Manufacturer differs ({candidate_part.manufacturer} vs {expected_mfg})"
        return 0.0, None, f"Candidate manufacturer missing (expected {expected_mfg})"

    if text_signals.manufacturer_similarity > 0.0:
        return (
            round(text_signals.manufacturer_similarity, 4),
            f"Query matched manufacturer '{candidate_part.manufacturer}'",
            None,
        )
    return 0.0, None, None


def _compute_best_fuzzy_signal(text_signals: TextMatchSignal) -> float:
    return round(
        max(
            text_signals.name_similarity,
            text_signals.part_number_similarity,
            text_signals.description_similarity,
            text_signals.alias_similarity,
            text_signals.manufacturer_similarity,
        ),
        4,
    )


def score_and_explain_candidate(
    candidate: SearchCandidateInput,
    *,
    norm_mfg_filter: Optional[str] = None,
    query_specs: Optional[ExtractedTechnicalSpecs] = None,
    query_category: Optional[str] = None,
    explicit_target_specs: Optional[ExtractedTechnicalSpecs] = None,
    explicit_target_category: Optional[str] = None,
    ranking_config: Optional[RankingConfig] = None,
    reference_time: Optional[datetime] = None,
) -> Tuple[PartSearchItem, Tuple[object, ...]]:
    """Compute explainable ranking signals, separated dimensions, and deterministic sort key."""
    cfg = ranking_config or RankingConfig()
    ref_time = reference_time or datetime.now(timezone.utc)
    part = candidate.part
    tier = candidate.match_tier
    text_signals = candidate.text_signals

    best_fuzzy = _compute_best_fuzzy_signal(text_signals)
    best_text_proxy = max(text_signals.fts_rank, best_fuzzy, 1.0 if tier in _TIER_EXACT_FACTOR else 0.0)

    (
        compat_class,
        is_valid_alternative,
        requires_validation,
        tech_attr_sim,
        compat_matches,
        compat_negatives,
        missing_specs,
    ) = _evaluate_candidate_compatibility(
        part,
        tier,
        explicit_target_specs=explicit_target_specs,
        explicit_target_category=explicit_target_category,
        query_specs=query_specs,
        query_category=query_category,
        text_similarity=best_text_proxy,
        same_target_identity=candidate.same_target_identity,
    )

    (
        avail_raw,
        fresh_raw,
        stock_summary,
        uniform_price,
        uniform_currency,
        stock_negative,
    ) = _compute_stock_signals(candidate.inventory_listings, cfg, ref_time)

    mfg_raw, mfg_pos, mfg_neg = _compute_manufacturer_signal(
        part,
        text_signals,
        norm_mfg_filter,
        query_specs,
        explicit_target_specs,
    )

    # Individual signal contributions
    exact_raw = (
        getattr(cfg, _TIER_EXACT_FACTOR[tier])
        if tier in _TIER_EXACT_FACTOR
        else 0.0
    )
    fts_raw = min(1.0, max(0.0, text_signals.fts_rank)) if tier == SearchMatchTier.FULL_TEXT else 0.0
    fuzzy_raw = min(1.0, max(0.0, best_fuzzy)) if tier == SearchMatchTier.FUZZY else 0.0
    compat_raw = _COMPATIBILITY_RAW_SCORE[compat_class]

    signals: List[RankSignalContribution] = [
        RankSignalContribution(
            signal="exact_identifier_match",
            raw_value=round(exact_raw, 4),
            weight=cfg.exact_match_weight,
            contribution=round(exact_raw * cfg.exact_match_weight, 4),
            matched=exact_raw > 0.0,
            detail=(
                f"Authoritative {tier.value} match"
                if exact_raw > 0.0
                else "No exact canonical, alias, or manufacturer-qualified identifier match"
            ),
        ),
        RankSignalContribution(
            signal="full_text_relevance",
            raw_value=round(fts_raw, 4),
            weight=cfg.full_text_weight,
            contribution=round(fts_raw * cfg.full_text_weight, 4),
            matched=fts_raw > 0.0,
            detail=(
                f"Full-text rank {fts_raw:.3f} across {', '.join(text_signals.matched_fields) or 'text index'}"
                if fts_raw > 0.0
                else "Full-text signal inactive for this match tier"
            ),
        ),
        RankSignalContribution(
            signal="fuzzy_similarity",
            raw_value=round(fuzzy_raw, 4),
            weight=cfg.fuzzy_similarity_weight,
            contribution=round(fuzzy_raw * cfg.fuzzy_similarity_weight, 4),
            matched=fuzzy_raw > 0.0,
            detail=(
                f"Best trigram similarity {fuzzy_raw:.3f} on {', '.join(text_signals.matched_fields) or 'text fields'}"
                if fuzzy_raw > 0.0
                else "Fuzzy similarity inactive for this match tier"
            ),
        ),
        RankSignalContribution(
            signal="technical_attribute_similarity",
            raw_value=round(tech_attr_sim, 4),
            weight=cfg.technical_attribute_weight,
            contribution=round(tech_attr_sim * cfg.technical_attribute_weight, 4),
            matched=tech_attr_sim > 0.0,
            detail=(
                compat_matches[0]
                if compat_matches
                else "No matching normalized engineering attributes compared"
            ),
        ),
        RankSignalContribution(
            signal="compatibility_classification",
            raw_value=round(compat_raw, 4),
            weight=cfg.compatibility_weight,
            contribution=round(compat_raw * cfg.compatibility_weight, 4),
            matched=compat_class in (CompatibilityClassification.EXACT, CompatibilityClassification.POTENTIAL_ALTERNATIVE),
            detail=f"Technical compatibility classified as {compat_class.value}",
        ),
        RankSignalContribution(
            signal="manufacturer_match",
            raw_value=round(mfg_raw, 4),
            weight=cfg.manufacturer_match_weight,
            contribution=round(mfg_raw * cfg.manufacturer_match_weight, 4),
            matched=mfg_raw > 0.0,
            detail=mfg_pos or mfg_neg or "No manufacturer constraint in query",
        ),
        RankSignalContribution(
            signal="inventory_availability",
            raw_value=round(avail_raw, 4),
            weight=cfg.inventory_availability_weight,
            contribution=round(avail_raw * cfg.inventory_availability_weight, 4),
            matched=avail_raw > 0.0,
            detail=(
                f"{stock_summary.total_free_quantity} free unit(s) across {stock_summary.listing_count} verified listing(s)"
                if stock_summary.in_stock
                else "Zero verified free stock available"
            ),
        ),
        RankSignalContribution(
            signal="inventory_freshness",
            raw_value=round(fresh_raw, 4),
            weight=cfg.inventory_freshness_weight,
            contribution=round(fresh_raw * cfg.inventory_freshness_weight, 4),
            matched=fresh_raw > 0.0,
            detail=f"Inventory verification status: {stock_summary.freshness_status}",
        ),
    ]

    if compat_class == CompatibilityClassification.INCOMPATIBLE and cfg.incompatible_penalty > 0:
        signals.append(
            RankSignalContribution(
                signal="incompatible_penalty",
                raw_value=1.0,
                weight=cfg.incompatible_penalty,
                contribution=round(-cfg.incompatible_penalty, 4),
                matched=False,
                detail="Confirmed critical technical conflict demotes candidate and disables replacement eligibility",
            )
        )

    max_positive_weight = (
        cfg.exact_match_weight
        + max(cfg.full_text_weight, cfg.fuzzy_similarity_weight)
        + cfg.technical_attribute_weight
        + cfg.compatibility_weight
        + cfg.manufacturer_match_weight
        + cfg.inventory_availability_weight
        + cfg.inventory_freshness_weight
    )
    raw_positive_sum = sum(s.contribution for s in signals if s.contribution > 0)
    if max_positive_weight > 0:
        normalized_score = raw_positive_sum / max_positive_weight
    else:
        normalized_score = 0.0
    if compat_class == CompatibilityClassification.INCOMPATIBLE:
        normalized_score -= cfg.incompatible_penalty
    final_score = round(max(0.0, min(1.0, normalized_score)), 4)

    matching_signals: List[str] = []
    if exact_raw > 0:
        matching_signals.append(f"{tier.value} exact match (+{round(exact_raw * cfg.exact_match_weight, 4)})")
    if fts_raw > 0:
        matching_signals.append(f"Full-text relevance {fts_raw:.3f} (+{round(fts_raw * cfg.full_text_weight, 4)})")
    if fuzzy_raw > 0:
        matching_signals.append(f"Fuzzy trigram similarity {fuzzy_raw:.3f} (+{round(fuzzy_raw * cfg.fuzzy_similarity_weight, 4)})")
    matching_signals.extend(compat_matches)
    if mfg_pos:
        matching_signals.append(mfg_pos)
    if stock_summary.in_stock:
        matching_signals.append(
            f"Verified stock: {stock_summary.total_free_quantity} free unit(s), freshness {stock_summary.freshness_status}"
        )

    negative_signals: List[str] = []
    if compat_class == CompatibilityClassification.INCOMPATIBLE:
        negative_signals.append("INCOMPATIBLE: confirmed critical technical conflict prevents substitution")
    negative_signals.extend(compat_negatives)
    if mfg_neg:
        negative_signals.append(mfg_neg)
    if stock_negative:
        negative_signals.append(stock_negative)

    ranking_reasons: List[str] = []
    if compat_class == CompatibilityClassification.INCOMPATIBLE:
        ranking_reasons.append(
            "Demoted below valid candidates due to INCOMPATIBLE critical technical conflict(s); high text similarity cannot override incompatibility."
        )
    elif tier in _TIER_EXACT_FACTOR:
        ranking_reasons.append(
            f"Prioritized in exact match tier {tier.value} (rank {_TIER_PRIORITY_RANK[tier]}); authoritative exact matches always rank above full-text and fuzzy results."
        )
    else:
        ranking_reasons.append(
            f"Ranked within non-exact results using {tier.value} text match, technical compatibility ({compat_class.value}), and verified inventory signals."
        )

    if stock_summary.in_stock:
        ranking_reasons.append(
            f"Available verified inventory ({stock_summary.total_free_quantity} free units, {stock_summary.freshness_status}) contributed positively."
        )
    else:
        ranking_reasons.append("No verified free inventory currently available.")

    avail_contrib = next(s.contribution for s in signals if s.signal == "inventory_availability")
    fresh_contrib = next(s.contribution for s in signals if s.signal == "inventory_freshness")

    breakdown = SearchRankingBreakdown(
        final_score=final_score,
        is_probability=False,
        priority_tier=tier,
        priority_rank=_TIER_PRIORITY_RANK[tier],
        compatibility_classification=compat_class,
        is_valid_alternative=is_valid_alternative,
        requires_engineering_validation=requires_validation,
        signals=signals,
        matching_signals=matching_signals,
        negative_signals=negative_signals,
        missing_specifications=missing_specs,
        inventory_availability_contribution=avail_contrib,
        inventory_freshness_contribution=fresh_contrib,
        ranking_reasons=ranking_reasons,
    )

    dimensions = SeparatedSearchDimensions(
        search_relevance=final_score,
        technical_compatibility=compat_class,
        is_valid_alternative=is_valid_alternative,
        requires_engineering_validation=requires_validation,
        stock_availability=stock_summary,
        distance_km=None,
        unit_price=uniform_price,
        currency=uniform_currency,
        delivery_estimate=None,
    )

    item = PartSearchItem(
        part=part,
        match_tier=tier,
        priority_rank=_TIER_PRIORITY_RANK[tier],
        relevance_score=final_score,
        text_signals=text_signals,
        compatibility_classification=compat_class,
        is_valid_alternative=is_valid_alternative,
        requires_engineering_validation=requires_validation,
        ranking_explanation=breakdown,
        dimensions=dimensions,
        explanation=candidate.retrieval_explanation,
        inventory_listings=candidate.inventory_listings,
        total_free_quantity=stock_summary.total_free_quantity,
    )

    # Strict deterministic sort key:
    # 0..2: Valid exact matches (CANONICAL < ALIAS < MFG_QUALIFIED)
    # 3: Valid non-exact matches (FTS / FUZZY ordered by compat group then score)
    # 4: Any INCOMPATIBLE candidate (strictly demoted below all compatible/related items)
    if compat_class == CompatibilityClassification.INCOMPATIBLE:
        exact_group = 4
    elif tier == SearchMatchTier.CANONICAL_PART_NUMBER:
        exact_group = 0
    elif tier == SearchMatchTier.REGISTERED_ALIAS:
        exact_group = 1
    elif tier == SearchMatchTier.MANUFACTURER_QUALIFIED:
        exact_group = 2
    else:
        exact_group = 3

    sort_key = (
        exact_group,
        _COMPAT_SORT_ORDER[compat_class],
        -final_score,
        _TIER_PRIORITY_RANK[tier],
        -stock_summary.total_free_quantity,
        part.canonical_part_number,
        str(part.id),
    )
    return item, sort_key


def rank_search_candidates(
    candidates: Sequence[SearchCandidateInput],
    *,
    norm_mfg_filter: Optional[str] = None,
    query_specs: Optional[ExtractedTechnicalSpecs] = None,
    query_category: Optional[str] = None,
    explicit_target_specs: Optional[ExtractedTechnicalSpecs] = None,
    explicit_target_category: Optional[str] = None,
    ranking_config: Optional[RankingConfig] = None,
    exclude_incompatible: bool = False,
    reference_time: Optional[datetime] = None,
) -> List[PartSearchItem]:
    """Score, attach explainability metadata to, and deterministically rank search candidates."""
    scored: List[Tuple[Tuple[object, ...], PartSearchItem]] = []
    for candidate in candidates:
        item, sort_key = score_and_explain_candidate(
            candidate,
            norm_mfg_filter=norm_mfg_filter,
            query_specs=query_specs,
            query_category=query_category,
            explicit_target_specs=explicit_target_specs,
            explicit_target_category=explicit_target_category,
            ranking_config=ranking_config,
            reference_time=reference_time,
        )
        if exclude_incompatible and item.compatibility_classification == CompatibilityClassification.INCOMPATIBLE:
            continue
        scored.append((sort_key, item))

    scored.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in scored]
