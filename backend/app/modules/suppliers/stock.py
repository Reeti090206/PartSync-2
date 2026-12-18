"""Integrated Phase 4 Part Search + Phase 5 Verified Inventory Stock Discovery."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import status
from sqlalchemy import Float, cast, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.db.enums import InventoryVerificationStatus, VerificationStatus
from app.modules.compatibility.schemas import CompatibilityClassification
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.search.schemas import PartSearchRequest, SearchMatchTier
from app.modules.search.service import search_parts_for_api
from app.modules.suppliers.geo import (
    has_usable_coordinates,
    haversine_km,
    is_postgresql_session,
    mask_distance_for_privacy,
    pg_distance_km_expr,
)
from app.modules.suppliers.schemas import (
    StockDiscoveryOffer,
    StockDiscoveryRequest,
    StockDiscoveryResponse,
)
from app.modules.suppliers.service import (
    SUPPLIER_ELIGIBLE_ORG_TYPES,
    _batch_supplier_stats_and_brands,
    _resolve_reference_coordinates,
    build_public_supplier_profile,
)


def _freshness_label(last_verified_at: datetime, now: datetime) -> str:
    ts = last_verified_at if last_verified_at.tzinfo else last_verified_at.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (now - ts).total_seconds() / 86400.0)
    if age_days <= 7.0:
        return "FRESH"
    if age_days <= 30.0:
        return "RECENT"
    if age_days <= 90.0:
        return "AGING"
    return "STALE"


def _compatibility_warning_note(
    *,
    match_tier: SearchMatchTier,
    classification: CompatibilityClassification,
    requires_validation: bool,
) -> str:
    if classification == CompatibilityClassification.INCOMPATIBLE:
        return "Incompatible specification conflict detected; not suitable as a replacement."
    if match_tier == SearchMatchTier.FUZZY:
        return "Fuzzy text match only — verify exact part number and engineering specs before procurement."
    if classification == CompatibilityClassification.POTENTIAL_ALTERNATIVE or requires_validation:
        return "Potential alternative; engineering validation required before substitution."
    if classification == CompatibilityClassification.RELATED:
        return "Related component only; not verified as directly interchangeable."
    return "Exact match verified against part identity and technical attributes."


def _extract_unit_label(specs: Optional[dict]) -> str:
    if isinstance(specs, dict):
        unit_val = specs.get("unit") or specs.get("uom")
        if isinstance(unit_val, str) and unit_val.strip():
            return unit_val.strip()[:24]
    return "units"


def discover_supplier_stock(
    db: Session,
    payload: StockDiscoveryRequest,
    caller: CallerContext,
) -> StockDiscoveryResponse:
    """Discover verified supplier stock matching Phase 4 part search without N+1 queries or reserved leakage."""
    ref_lat, ref_lon = _resolve_reference_coordinates(
        db,
        lat=payload.lat,
        lon=payload.lon,
        use_my_location=payload.use_my_location,
        caller=caller,
    )
    if payload.radius_km is not None and (ref_lat is None or ref_lon is None):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "REFERENCE_LOCATION_REQUIRED",
            "Provide lat/lon or ensure your organization has valid coordinates when filtering by radius_km.",
        )

    search_resp = search_parts_for_api(
        db,
        PartSearchRequest(
            query=payload.query,
            manufacturer=payload.manufacturer,
            category=payload.category,
            in_stock_only=True,
            exclude_incompatible=payload.exclude_incompatible,
            target_part_id=payload.target_part_id,
            target_specs=payload.target_specs,
            page=1,
            page_size=100,
        ),
        caller,
    )

    candidate_org_ids: set[UUID] = set()
    for part_item in search_resp.items:
        for listing in part_item.inventory_listings:
            candidate_org_ids.add(listing.organization.id)

    if not candidate_org_ids:
        return StockDiscoveryResponse(
            query_original=search_resp.query_original,
            query_normalized=search_resp.query_normalized,
            exact_match_found=search_resp.exact_match_found,
            items=[],
            total=0,
            page=payload.page,
            page_size=payload.page_size,
            total_pages=1,
            applied_filters=payload.model_dump(exclude_none=True),
        )

    # Batch-load verified discoverable Organization records + PostGIS distances if applicable
    org_id_list = sorted(candidate_org_ids, key=str)
    use_pg_geo = is_postgresql_session(db) and ref_lat is not None and ref_lon is not None
    distance_by_org: Dict[UUID, float] = {}
    org_map: Dict[UUID, Organization] = {}

    if use_pg_geo:
        assert ref_lat is not None and ref_lon is not None
        dist_expr = cast(pg_distance_km_expr(ref_lat, ref_lon), Float).label("distance_km")
        rows = db.execute(
            select(Organization, dist_expr).where(Organization.id.in_(org_id_list))
        ).all()
        for org, dist_val in rows:
            org_map[org.id] = org
            if dist_val is not None:
                distance_by_org[org.id] = float(dist_val)
    else:
        orgs = db.execute(select(Organization).where(Organization.id.in_(org_id_list))).scalars().all()
        for org in orgs:
            org_map[org.id] = org
            if ref_lat is not None and ref_lon is not None and has_usable_coordinates(org.latitude, org.longitude):
                distance_by_org[org.id] = haversine_km(ref_lat, ref_lon, org.latitude, org.longitude)

    stats_map, brands_map = _batch_supplier_stats_and_brands(db, org_id_list)
    city_filter = payload.city.strip().lower() if payload.city and payload.city.strip() else None
    now = datetime.now(timezone.utc)

    offers: List[tuple[int, float, StockDiscoveryOffer]] = []
    for part_item in search_resp.items:
        is_fuzzy = part_item.match_tier == SearchMatchTier.FUZZY
        if payload.exact_only and part_item.match_tier not in {
            SearchMatchTier.CANONICAL_PART_NUMBER,
            SearchMatchTier.REGISTERED_ALIAS,
            SearchMatchTier.MANUFACTURER_QUALIFIED,
        }:
            continue
        unit_label = _extract_unit_label(part_item.part.specs)
        note = _compatibility_warning_note(
            match_tier=part_item.match_tier,
            classification=part_item.compatibility_classification,
            requires_validation=part_item.requires_engineering_validation,
        )

        for listing in part_item.inventory_listings:
            if listing.verification_status != InventoryVerificationStatus.VERIFIED:
                continue
            if listing.free_quantity < payload.min_quantity:
                continue
            if payload.condition is not None and listing.condition != payload.condition:
                continue
            if listing.is_own_organization and not payload.include_own_organization:
                continue

            org = org_map.get(listing.organization.id)
            if org is None:
                continue
            if org.verification_status != VerificationStatus.VERIFIED:
                continue
            if not org.is_discoverable and not listing.is_own_organization:
                continue
            if org.org_type not in SUPPLIER_ELIGIBLE_ORG_TYPES:
                continue
            if city_filter and org.city.strip().lower() != city_filter:
                continue

            raw_dist = distance_by_org.get(org.id)
            if payload.radius_km is not None:
                if raw_dist is None or raw_dist > payload.radius_km:
                    continue

            public_supplier = build_public_supplier_profile(
                org,
                stats=stats_map.get(org.id),
                inventory_manufacturers=brands_map.get(org.id, []),
                distance_km=raw_dist,
            )
            masked_dist = mask_distance_for_privacy(raw_dist, bool(org.hide_exact_coordinates))
            offer = StockDiscoveryOffer(
                supplier=public_supplier,
                part=part_item.part,
                inventory_id=listing.inventory_id,
                free_quantity=listing.free_quantity,
                unit=unit_label,
                condition=listing.condition,
                unit_price=listing.unit_price,
                currency=listing.currency if listing.unit_price is not None else None,
                last_verified_at=listing.last_verified_at,
                freshness_status=_freshness_label(listing.last_verified_at, now),
                location_label=f"{org.city}, {org.state}, {org.country}",
                distance_km=masked_dist,
                match_tier=part_item.match_tier,
                compatibility_classification=part_item.compatibility_classification,
                is_valid_alternative=part_item.is_valid_alternative,
                requires_engineering_validation=part_item.requires_engineering_validation or is_fuzzy,
                is_fuzzy_match=is_fuzzy,
                compatibility_note=note,
                is_own_organization=listing.is_own_organization,
            )
            offers.append((part_item.priority_rank, part_item.relevance_score, offer))

    if payload.sort_by == "distance":
        offers.sort(
            key=lambda row: (
                row[2].distance_km if row[2].distance_km is not None else float("inf"),
                row[0],
                -row[2].free_quantity,
                str(row[2].inventory_id),
            )
        )
    elif payload.sort_by == "quantity":
        offers.sort(
            key=lambda row: (
                -row[2].free_quantity,
                row[0],
                row[2].distance_km if row[2].distance_km is not None else float("inf"),
                str(row[2].inventory_id),
            )
        )
    elif payload.sort_by == "price":
        offers.sort(
            key=lambda row: (
                row[2].unit_price is None,
                row[2].unit_price if row[2].unit_price is not None else 0,
                row[0],
                row[2].distance_km if row[2].distance_km is not None else float("inf"),
                str(row[2].inventory_id),
            )
        )
    else:
        offers.sort(
            key=lambda row: (
                row[0],
                -row[1],
                row[2].distance_km if row[2].distance_km is not None else float("inf"),
                -row[2].free_quantity,
                str(row[2].inventory_id),
            )
        )

    all_offers = [row[2] for row in offers]
    total_items = len(all_offers)
    total_pages = max(1, (total_items + payload.page_size - 1) // payload.page_size)
    start = (payload.page - 1) * payload.page_size
    page_items = all_offers[start : start + payload.page_size]

    return StockDiscoveryResponse(
        query_original=search_resp.query_original,
        query_normalized=search_resp.query_normalized,
        exact_match_found=search_resp.exact_match_found,
        items=page_items,
        total=total_items,
        page=payload.page,
        page_size=payload.page_size,
        total_pages=total_pages,
        applied_filters=payload.model_dump(exclude_none=True),
    )
