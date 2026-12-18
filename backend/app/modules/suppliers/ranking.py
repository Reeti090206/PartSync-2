"""Explainable multi-factor supplier discovery ranking & recommendation engine (Checkpoint 6.5)."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Optional, Sequence
from uuid import UUID

from app.db.enums import VerificationStatus
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.search.schemas import SearchMatchTier
from app.modules.suppliers.schemas import (
    StockDiscoveryOffer,
    SupplierRankSignal,
    SupplierRankingBreakdown,
    SupplierRankingConfig,
    SupplierResponseMetrics,
    SupplierSeparatedDimensions,
)

_MATCH_TIER_RAW: Dict[SearchMatchTier, float] = {
    SearchMatchTier.CANONICAL_PART_NUMBER: 1.00,
    SearchMatchTier.REGISTERED_ALIAS: 0.92,
    SearchMatchTier.MANUFACTURER_QUALIFIED: 0.88,
    SearchMatchTier.FULL_TEXT: 0.55,
    SearchMatchTier.FUZZY: 0.30,
}

_COMPATIBILITY_RAW: Dict[CompatibilityClassification, float] = {
    CompatibilityClassification.EXACT: 1.00,
    CompatibilityClassification.POTENTIAL_ALTERNATIVE: 0.65,
    CompatibilityClassification.RELATED: 0.25,
    CompatibilityClassification.INCOMPATIBLE: 0.00,
}


def _freshness_raw(last_verified_at: datetime, now: datetime, full_days: float, stale_days: float) -> float:
    ts = last_verified_at if last_verified_at.tzinfo else last_verified_at.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (now - ts).total_seconds() / 86400.0)
    if age_days <= full_days:
        return 1.0
    if age_days >= stale_days:
        return 0.1
    return round(1.0 - 0.9 * ((age_days - full_days) / (stale_days - full_days)), 4)


def _availability_raw(free_quantity: int, min_quantity: int) -> float:
    if free_quantity <= 0:
        return 0.0
    target = max(1, min_quantity)
    # Full score once quantity is >= 2x required quantity, scaled smoothly from 0.5 at exact min_quantity
    ratio = free_quantity / target
    if ratio >= 2.0:
        return 1.0
    if ratio >= 1.0:
        return round(0.65 + 0.35 * (ratio - 1.0), 4)
    return round(0.5 * ratio, 4)


def _distance_raw(distance_km: Optional[float], scale_km: float) -> tuple[float, bool]:
    if distance_km is None:
        return 0.0, False
    # Exponential decay so nearby suppliers cleanly score higher while long-distance remains >0
    raw = math.exp(-max(0.0, distance_km) / scale_km)
    return round(raw, 4), True


def _price_raw(
    unit_price: Optional[Decimal],
    currency: Optional[str],
    min_price_by_currency: Dict[str, Decimal],
    max_price_by_currency: Dict[str, Decimal],
) -> tuple[float, bool, str]:
    if unit_price is None or currency is None:
        return 0.0, False, "Public unit price not disclosed."
    min_p = min_price_by_currency.get(currency)
    max_p = max_price_by_currency.get(currency)
    if min_p is None or max_p is None or unit_price <= 0:
        return 0.0, False, "Insufficient comparable pricing data."
    if max_p == min_p:
        return 1.0, True, f"Uniform public price ({currency} {unit_price:.2f})."
    # Normalize cleanly within SAME currency only (never invent FX conversions!)
    span = float(max_p - min_p)
    pos = float(max_p - unit_price) / span
    return round(0.4 + 0.6 * pos, 4), True, f"Competitive public price within {currency} offers."


def score_supplier_offer(
    offer: StockDiscoveryOffer,
    *,
    min_quantity: int,
    now: datetime,
    config: SupplierRankingConfig,
    min_price_by_currency: Dict[str, Decimal],
    max_price_by_currency: Dict[str, Decimal],
    response_metrics: Optional[SupplierResponseMetrics] = None,
) -> SupplierRankingBreakdown:
    """Compute explainable, non-probabilistic ranking signals for a single supplier offer."""
    reasons: List[str] = []
    warnings: List[str] = []
    signals: List[SupplierRankSignal] = []

    match_raw = _MATCH_TIER_RAW.get(offer.match_tier, 0.3)
    match_contrib = round(match_raw * config.exact_match_weight, 4)
    signals.append(
        SupplierRankSignal(
            signal="part_match_tier",
            raw_value=match_raw,
            weight=config.exact_match_weight,
            contribution=match_contrib,
            available=True,
            detail=f"Matched via {offer.match_tier.value}.",
        )
    )
    if offer.match_tier in {
        SearchMatchTier.CANONICAL_PART_NUMBER,
        SearchMatchTier.REGISTERED_ALIAS,
        SearchMatchTier.MANUFACTURER_QUALIFIED,
    }:
        reasons.append(f"Exact part identity match ({offer.match_tier.value}).")
    elif offer.match_tier == SearchMatchTier.FUZZY:
        warnings.append("Fuzzy text match only — manual part-number confirmation required.")

    compat_raw = _COMPATIBILITY_RAW.get(offer.compatibility_classification, 0.25)
    compat_contrib = round(compat_raw * config.compatibility_weight, 4)
    signals.append(
        SupplierRankSignal(
            signal="compatibility_classification",
            raw_value=compat_raw,
            weight=config.compatibility_weight,
            contribution=compat_contrib,
            available=True,
            detail=f"Compatibility is {offer.compatibility_classification.value}.",
        )
    )
    if offer.compatibility_classification == CompatibilityClassification.INCOMPATIBLE:
        warnings.append("Incompatible technical specification conflict — excluded from valid recommendations.")
    elif offer.requires_engineering_validation:
        warnings.append("Engineering validation required before substitution.")

    avail_raw = _availability_raw(offer.free_quantity, min_quantity)
    avail_contrib = round(avail_raw * config.availability_weight, 4)
    signals.append(
        SupplierRankSignal(
            signal="stock_availability",
            raw_value=avail_raw,
            weight=config.availability_weight,
            contribution=avail_contrib,
            available=True,
            detail=f"{offer.free_quantity} {offer.unit} free stock (requested {min_quantity}).",
        )
    )
    if offer.free_quantity >= min_quantity:
        reasons.append(f"Satisfies required quantity ({offer.free_quantity} >= {min_quantity}).")

    dist_raw, dist_avail = _distance_raw(offer.distance_km, config.distance_scale_km)
    dist_contrib = round(dist_raw * config.distance_weight, 4) if dist_avail else 0.0
    signals.append(
        SupplierRankSignal(
            signal="geographic_distance",
            raw_value=dist_raw,
            weight=config.distance_weight,
            contribution=dist_contrib,
            available=dist_avail,
            detail=(
                f"Approximately {offer.distance_km:.2f} km away."
                if dist_avail and offer.distance_km is not None
                else "Supplier distance unavailable (missing buyer or supplier coordinates)."
            ),
        )
    )
    if dist_avail and offer.distance_km is not None and offer.distance_km <= 50.0:
        reasons.append(f"Nearby location ({offer.distance_km:.1f} km).")

    fresh_raw = _freshness_raw(
        offer.last_verified_at,
        now,
        config.freshness_full_days,
        config.freshness_stale_days,
    )
    fresh_contrib = round(fresh_raw * config.freshness_weight, 4)
    signals.append(
        SupplierRankSignal(
            signal="inventory_freshness",
            raw_value=fresh_raw,
            weight=config.freshness_weight,
            contribution=fresh_contrib,
            available=True,
            detail=f"Inventory freshness status is {offer.freshness_status}.",
        )
    )
    if offer.freshness_status == "FRESH":
        reasons.append("Recently verified inventory.")

    price_raw, price_avail, price_detail = _price_raw(
        offer.unit_price,
        offer.currency,
        min_price_by_currency,
        max_price_by_currency,
    )
    price_contrib = round(price_raw * config.price_weight, 4) if price_avail else 0.0
    signals.append(
        SupplierRankSignal(
            signal="unit_price",
            raw_value=price_raw,
            weight=config.price_weight,
            contribution=price_contrib,
            available=price_avail,
            detail=price_detail,
        )
    )

    is_verified = offer.supplier.verification_status == VerificationStatus.VERIFIED
    verif_raw = 1.0 if is_verified else 0.0
    verif_contrib = round(verif_raw * config.verification_weight, 4)
    signals.append(
        SupplierRankSignal(
            signal="supplier_verification",
            raw_value=verif_raw,
            weight=config.verification_weight,
            contribution=verif_contrib,
            available=True,
            detail="Verified organization." if is_verified else "Unverified organization.",
        )
    )

    resp_rate = response_metrics.response_rate if response_metrics else None
    resp_avail = resp_rate is not None and response_metrics is not None and response_metrics.rfqs_received > 0
    resp_raw = float(resp_rate) if resp_avail and resp_rate is not None else 0.0
    resp_contrib = round(resp_raw * config.response_history_weight, 4) if resp_avail else 0.0
    signals.append(
        SupplierRankSignal(
            signal="response_history",
            raw_value=resp_raw,
            weight=config.response_history_weight,
            contribution=resp_contrib,
            available=resp_avail,
            detail=(
                f"Empirical RFQ response rate: {resp_raw:.0%} ({response_metrics.quotations_submitted}/{response_metrics.rfqs_received})."
                if resp_avail and response_metrics is not None
                else "No prior RFQ response history available; neutral zero contribution."
            ),
        )
    )

    raw_total = round(
        match_contrib
        + compat_contrib
        + avail_contrib
        + dist_contrib
        + fresh_contrib
        + price_contrib
        + verif_contrib
        + resp_contrib,
        4,
    )
    # Never allow an incompatible offer to rank as a valid high-scoring alternative
    if offer.compatibility_classification == CompatibilityClassification.INCOMPATIBLE:
        raw_total = min(raw_total, 0.15)

    dimensions = SupplierSeparatedDimensions(
        supplier_relevance_score=raw_total,
        compatibility_classification=offer.compatibility_classification,
        is_valid_alternative=offer.is_valid_alternative,
        requires_engineering_validation=offer.requires_engineering_validation,
        free_quantity=offer.free_quantity,
        distance_km=offer.distance_km,
        unit_price=offer.unit_price,
        currency=offer.currency,
        freshness_status=offer.freshness_status,
        verified_supplier=is_verified,
        response_rate=resp_rate,
    )

    return SupplierRankingBreakdown(
        final_score=raw_total,
        is_probability=False,
        dimensions=dimensions,
        signals=signals,
        reasons=reasons,
        warnings=warnings,
    )


def rank_and_optionally_deduplicate_offers(
    offers: Sequence[StockDiscoveryOffer],
    *,
    min_quantity: int = 1,
    deduplicate_by_supplier: bool = False,
    sort_by: str = "recommended",
    config: Optional[SupplierRankingConfig] = None,
    response_metrics_map: Optional[Dict[UUID, SupplierResponseMetrics]] = None,
    now: Optional[datetime] = None,
) -> List[StockDiscoveryOffer]:
    """Attach explainable rankings, optionally deduplicate by supplier, and sort deterministically."""
    cfg = config or SupplierRankingConfig()
    ref_now = now or datetime.now(timezone.utc)
    metrics_by_org = response_metrics_map or {}

    min_price_by_currency: Dict[str, Decimal] = {}
    max_price_by_currency: Dict[str, Decimal] = {}
    for offer in offers:
        if offer.unit_price is not None and offer.currency is not None and offer.unit_price > 0:
            cur = offer.currency
            min_price_by_currency[cur] = (
                offer.unit_price if cur not in min_price_by_currency else min(min_price_by_currency[cur], offer.unit_price)
            )
            max_price_by_currency[cur] = (
                offer.unit_price if cur not in max_price_by_currency else max(max_price_by_currency[cur], offer.unit_price)
            )

    scored: List[StockDiscoveryOffer] = []
    for offer in offers:
        breakdown = score_supplier_offer(
            offer,
            min_quantity=min_quantity,
            now=ref_now,
            config=cfg,
            min_price_by_currency=min_price_by_currency,
            max_price_by_currency=max_price_by_currency,
            response_metrics=metrics_by_org.get(offer.supplier.id),
        )
        scored.append(offer.model_copy(update={"ranking_explanation": breakdown}))

    def _sort_key(item: StockDiscoveryOffer) -> tuple:
        score = item.ranking_explanation.final_score if item.ranking_explanation else 0.0
        incompatible_flag = 1 if item.compatibility_classification == CompatibilityClassification.INCOMPATIBLE else 0
        exact_tier_flag = (
            0
            if item.match_tier
            in {
                SearchMatchTier.CANONICAL_PART_NUMBER,
                SearchMatchTier.REGISTERED_ALIAS,
                SearchMatchTier.MANUFACTURER_QUALIFIED,
            }
            else 1
        )
        dist = item.distance_km if item.distance_km is not None else float("inf")
        if sort_by == "distance":
            return (incompatible_flag, dist, exact_tier_flag, -score, -item.free_quantity, str(item.supplier.id), str(item.inventory_id))
        if sort_by == "quantity":
            return (incompatible_flag, -item.free_quantity, exact_tier_flag, -score, dist, str(item.supplier.id), str(item.inventory_id))
        if sort_by == "price":
            return (
                incompatible_flag,
                item.unit_price is None,
                item.unit_price if item.unit_price is not None else Decimal("0"),
                exact_tier_flag,
                -score,
                dist,
                str(item.supplier.id),
                str(item.inventory_id),
            )
        # "recommended" or "relevance"
        return (incompatible_flag, exact_tier_flag, -score, dist, -item.free_quantity, str(item.supplier.id), str(item.inventory_id))

    scored.sort(key=_sort_key)

    if not deduplicate_by_supplier:
        return scored

    # Keep the best-ranked offer per supplier and record extra matching count
    best_by_supplier: Dict[UUID, StockDiscoveryOffer] = {}
    extra_counts: Dict[UUID, int] = {}
    ordered_supplier_ids: List[UUID] = []
    for offer in scored:
        sid = offer.supplier.id
        if sid not in best_by_supplier:
            best_by_supplier[sid] = offer
            extra_counts[sid] = 0
            ordered_supplier_ids.append(sid)
        else:
            extra_counts[sid] += 1

    return [
        best_by_supplier[sid].model_copy(update={"other_matching_listings_count": extra_counts[sid]})
        for sid in ordered_supplier_ids
    ]
