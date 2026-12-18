from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Sequence
from uuid import UUID

from fastapi import status
from sqlalchemy import Float, cast, func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.rbac import ensure_owner_or_admin
from app.db.enums import InventoryVerificationStatus, OrgType, VerificationStatus
from app.modules.auth.models import User
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part
from app.modules.organizations.dependencies import CallerContext
from app.modules.organizations.models import Organization
from app.modules.suppliers.geo import (
    bounding_box,
    has_usable_coordinates,
    haversine_km,
    is_postgresql_session,
    mask_distance_for_privacy,
    pg_distance_km_expr,
    pg_within_radius_expr,
)
from app.modules.suppliers.schemas import (
    SupplierDiscoveryResponse,
    SupplierProfilePublic,
    SupplierProfileSelfResponse,
    SupplierProfileUpdateRequest,
    SupplierStatistics,
)

SUPPLIER_ELIGIBLE_ORG_TYPES = (
    OrgType.SUPPLIER,
    OrgType.REPAIR_SHOP,
    OrgType.FACTORY,
)


def _clean_string_list(values: Optional[Sequence[str]], max_len: int = 80) -> List[str]:
    if not values:
        return []
    seen: set[str] = set()
    result: List[str] = []
    for raw in values:
        cleaned = " ".join(raw.strip().split())
        if not cleaned or len(cleaned) > max_len:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def _batch_supplier_stats_and_brands(
    db: Session,
    org_ids: Sequence[UUID],
) -> tuple[Dict[UUID, SupplierStatistics], Dict[UUID, List[str]]]:
    """Batch-load verified inventory statistics and observed manufacturers in 2 bounded queries (no N+1)."""
    if not org_ids:
        return {}, {}

    stats_stmt = (
        select(
            Inventory.organization_id,
            func.count(Inventory.id),
            func.coalesce(func.sum(Inventory.available_quantity - Inventory.reserved_quantity), 0),
            func.count(func.distinct(Inventory.part_id)),
            func.max(Inventory.updated_at),
        )
        .where(
            Inventory.organization_id.in_(org_ids),
            Inventory.verification_status == InventoryVerificationStatus.VERIFIED,
        )
        .group_by(Inventory.organization_id)
    )
    stats_map: Dict[UUID, SupplierStatistics] = {}
    for org_id, count_rows, free_sum, distinct_parts, last_upd in db.execute(stats_stmt).all():
        stats_map[org_id] = SupplierStatistics(
            active_verified_listings=int(count_rows or 0),
            total_free_units=max(0, int(free_sum or 0)),
            distinct_verified_parts=int(distinct_parts or 0),
            last_inventory_updated_at=last_upd if isinstance(last_upd, datetime) else None,
        )

    brands_stmt = (
        select(Inventory.organization_id, Part.manufacturer)
        .join(Part, Part.id == Inventory.part_id)
        .where(
            Inventory.organization_id.in_(org_ids),
            Inventory.verification_status == InventoryVerificationStatus.VERIFIED,
            Part.manufacturer.is_not(None),
        )
        .distinct()
    )
    brands_map: Dict[UUID, List[str]] = {}
    for org_id, manufacturer in db.execute(brands_stmt).all():
        if manufacturer and manufacturer.strip():
            brands_map.setdefault(org_id, []).append(manufacturer.strip())

    return stats_map, brands_map


def build_public_supplier_profile(
    org: Organization,
    *,
    stats: Optional[SupplierStatistics] = None,
    inventory_manufacturers: Optional[Sequence[str]] = None,
    distance_km: Optional[float] = None,
) -> SupplierProfilePublic:
    """Construct a sanitized public supplier profile respecting coordinate and contact privacy."""
    declared = _clean_string_list(getattr(org, "supported_manufacturers", None) or [])
    observed = _clean_string_list(inventory_manufacturers or [])
    merged_manufacturers = _clean_string_list([*observed, *declared])

    coords_hidden = bool(getattr(org, "hide_exact_coordinates", False))
    show_contact = bool(getattr(org, "show_public_contact", False))

    return SupplierProfilePublic(
        id=org.id,
        name=org.name,
        org_type=org.org_type,
        verification_status=org.verification_status,
        is_discoverable=bool(org.is_discoverable),
        public_description=org.public_description,
        supplier_categories=_clean_string_list(getattr(org, "supplier_categories", None) or []),
        supported_manufacturers=merged_manufacturers,
        city=org.city,
        state=org.state,
        country=org.country,
        latitude=None if coords_hidden else org.latitude,
        longitude=None if coords_hidden else org.longitude,
        coordinates_hidden=coords_hidden,
        distance_km=mask_distance_for_privacy(distance_km, coords_hidden),
        public_contact_email=org.public_contact_email if show_contact else None,
        public_contact_phone=org.public_contact_phone if show_contact else None,
        statistics=stats or SupplierStatistics(),
        response_metrics=None,
        is_synthetic=bool(org.is_synthetic),
    )


def _resolve_reference_coordinates(
    db: Session,
    *,
    lat: Optional[float],
    lon: Optional[float],
    use_my_location: bool,
    caller: Optional[CallerContext],
) -> tuple[Optional[float], Optional[float]]:
    if (lat is None) ^ (lon is None):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INCOMPLETE_COORDINATES",
            "Both latitude (lat) and longitude (lon) must be provided together.",
        )
    if lat is not None and lon is not None:
        if not has_usable_coordinates(lat, lon):
            raise AppException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "INVALID_COORDINATES",
                "Latitude must be between -90 and 90 and longitude between -180 and 180.",
            )
        return lat, lon
    if use_my_location and caller is not None:
        my_org = db.get(Organization, caller.organization_id)
        if my_org is not None and has_usable_coordinates(my_org.latitude, my_org.longitude):
            return my_org.latitude, my_org.longitude
    return None, None


def discover_suppliers(
    db: Session,
    *,
    q: Optional[str] = None,
    org_type: Optional[OrgType] = None,
    category: Optional[str] = None,
    manufacturer: Optional[str] = None,
    city: Optional[str] = None,
    state: Optional[str] = None,
    country: Optional[str] = None,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    radius_km: Optional[float] = None,
    sort_by: str = "name",
    use_my_location: bool = False,
    caller: Optional[CallerContext] = None,
    page: int = 1,
    page_size: int = 20,
) -> SupplierDiscoveryResponse:
    """List verified, discoverable suppliers with PostGIS/geospatial filtering and privacy guards."""
    if org_type is not None and org_type not in SUPPLIER_ELIGIBLE_ORG_TYPES:
        raise AppException(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SUPPLIER_ORG_TYPE",
            "Public discovery only supports SUPPLIER, REPAIR_SHOP, or FACTORY organizations.",
        )

    if sort_by not in {"name", "distance"}:
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "INVALID_SORT_OPTION",
            "sort_by must be either 'name' or 'distance'.",
        )

    ref_lat, ref_lon = _resolve_reference_coordinates(
        db, lat=lat, lon=lon, use_my_location=use_my_location, caller=caller
    )
    if radius_km is not None and (ref_lat is None or ref_lon is None):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "REFERENCE_LOCATION_REQUIRED",
            "Provide lat/lon or enable use_my_location with an authenticated organization to filter by radius_km.",
        )

    filters = [
        Organization.verification_status == VerificationStatus.VERIFIED,
        Organization.is_discoverable.is_(True),
        Organization.org_type.in_(SUPPLIER_ELIGIBLE_ORG_TYPES),
    ]
    if org_type is not None:
        filters.append(Organization.org_type == org_type)
    if city and city.strip():
        filters.append(func.lower(Organization.city) == city.strip().lower())
    if state and state.strip():
        filters.append(func.lower(Organization.state) == state.strip().lower())
    if country and country.strip():
        filters.append(func.lower(Organization.country) == country.strip().lower())
    if q and q.strip():
        pattern = f"%{q.strip().lower()}%"
        filters.append(
            or_(
                func.lower(Organization.name).like(pattern),
                func.lower(func.coalesce(Organization.public_description, "")).like(pattern),
                func.lower(Organization.city).like(pattern),
            )
        )

    use_pg_geo = is_postgresql_session(db) and ref_lat is not None and ref_lon is not None
    distance_by_org: Dict[UUID, float] = {}

    if use_pg_geo:
        assert ref_lat is not None and ref_lon is not None
        dist_expr = cast(pg_distance_km_expr(ref_lat, ref_lon), Float).label("distance_km")
        if radius_km is not None:
            filters.append(pg_within_radius_expr(ref_lat, ref_lon, radius_km))
        order_cols = (
            (dist_expr.asc(), Organization.name.asc(), Organization.id.asc())
            if sort_by == "distance"
            else (Organization.name.asc(), Organization.id.asc())
        )
        stmt = select(Organization, dist_expr).where(*filters).order_by(*order_cols)
        rows = db.execute(stmt).all()
        candidates = [org for org, _ in rows]
        for org, dist_val in rows:
            if dist_val is not None:
                distance_by_org[org.id] = float(dist_val)
    else:
        if ref_lat is not None and ref_lon is not None and radius_km is not None:
            min_lat, max_lat, min_lon, max_lon = bounding_box(ref_lat, ref_lon, radius_km)
            filters.extend(
                [
                    Organization.latitude >= min_lat,
                    Organization.latitude <= max_lat,
                    Organization.longitude >= min_lon,
                    Organization.longitude <= max_lon,
                ]
            )
        stmt = select(Organization).where(*filters).order_by(Organization.name.asc(), Organization.id.asc())
        raw_candidates = list(db.execute(stmt).scalars().all())
        candidates = []
        for org in raw_candidates:
            if ref_lat is not None and ref_lon is not None and has_usable_coordinates(org.latitude, org.longitude):
                dist = haversine_km(ref_lat, ref_lon, org.latitude, org.longitude)
                if radius_km is not None and dist > radius_km:
                    continue
                distance_by_org[org.id] = dist
            elif radius_km is not None:
                continue
            candidates.append(org)

        if sort_by == "distance" and ref_lat is not None and ref_lon is not None:
            candidates.sort(
                key=lambda o: (
                    distance_by_org.get(o.id, float("inf")),
                    o.name.lower(),
                    str(o.id),
                )
            )

    org_ids = [org.id for org in candidates]
    stats_map, brands_map = _batch_supplier_stats_and_brands(db, org_ids)

    cat_filter = category.strip().lower() if category and category.strip() else None
    mfg_filter = manufacturer.strip().lower() if manufacturer and manufacturer.strip() else None

    filtered_profiles: List[SupplierProfilePublic] = []
    for org in candidates:
        profile = build_public_supplier_profile(
            org,
            stats=stats_map.get(org.id),
            inventory_manufacturers=brands_map.get(org.id, []),
            distance_km=distance_by_org.get(org.id),
        )
        if cat_filter and not any(cat_filter in c.lower() for c in profile.supplier_categories):
            continue
        if mfg_filter and not any(mfg_filter in m.lower() for m in profile.supported_manufacturers):
            continue
        filtered_profiles.append(profile)

    total_items = len(filtered_profiles)
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_items = filtered_profiles[start : start + page_size]

    return SupplierDiscoveryResponse(
        items=page_items,
        total=total_items,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        applied_filters={
            "q": q.strip() if q and q.strip() else None,
            "org_type": org_type.value if org_type else None,
            "category": category.strip() if category and category.strip() else None,
            "manufacturer": manufacturer.strip() if manufacturer and manufacturer.strip() else None,
            "city": city.strip() if city and city.strip() else None,
            "state": state.strip() if state and state.strip() else None,
            "country": country.strip() if country and country.strip() else None,
            "lat": ref_lat,
            "lon": ref_lon,
            "radius_km": radius_km,
            "sort_by": sort_by,
        },
    )


def get_supplier_public_profile(
    db: Session,
    supplier_id: UUID,
    *,
    caller: Optional[CallerContext] = None,
) -> SupplierProfilePublic:
    """Retrieve a verified discoverable supplier profile (or caller's own org profile)."""
    org = db.get(Organization, supplier_id)
    if org is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "SUPPLIER_NOT_FOUND", "Supplier organization not found.")

    is_own_or_platform_admin = caller is not None and (
        caller.organization_id == org.id or caller.role.value == "NETWORK_ADMIN"
    )
    if not is_own_or_platform_admin:
        if (
            org.verification_status != VerificationStatus.VERIFIED
            or not org.is_discoverable
            or org.org_type not in SUPPLIER_ELIGIBLE_ORG_TYPES
        ):
            raise AppException(
                status.HTTP_404_NOT_FOUND,
                "SUPPLIER_NOT_FOUND",
                "Supplier organization is not verified or publicly discoverable.",
            )

    stats_map, brands_map = _batch_supplier_stats_and_brands(db, [org.id])
    return build_public_supplier_profile(
        org,
        stats=stats_map.get(org.id),
        inventory_manufacturers=brands_map.get(org.id, []),
    )


def get_my_supplier_profile(db: Session, current_user: User) -> SupplierProfileSelfResponse:
    """Retrieve authenticated user's own supplier profile and discoverability settings."""
    org = db.get(Organization, current_user.organization_id)
    if org is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "ORGANIZATION_NOT_FOUND", "Organization not found.")

    stats_map, brands_map = _batch_supplier_stats_and_brands(db, [org.id])
    public_view = build_public_supplier_profile(
        org,
        stats=stats_map.get(org.id),
        inventory_manufacturers=brands_map.get(org.id, []),
    )
    return SupplierProfileSelfResponse(
        **public_view.model_dump(),
        hide_exact_coordinates=bool(org.hide_exact_coordinates),
        show_public_contact=bool(org.show_public_contact),
        actual_latitude=org.latitude,
        actual_longitude=org.longitude,
        updated_at=org.updated_at,
    )


def update_my_supplier_profile(
    db: Session,
    payload: SupplierProfileUpdateRequest,
    current_user: User,
) -> SupplierProfileSelfResponse:
    """Update authenticated organization's own public supplier profile & privacy controls."""
    ensure_owner_or_admin(current_user, current_user.organization_id)

    org = db.get(Organization, current_user.organization_id)
    if org is None:
        raise AppException(status.HTTP_404_NOT_FOUND, "ORGANIZATION_NOT_FOUND", "Organization not found.")

    if payload.is_discoverable is not None:
        org.is_discoverable = payload.is_discoverable
    if "public_description" in payload.model_fields_set:
        org.public_description = payload.public_description.strip() if payload.public_description else None
    if payload.supplier_categories is not None:
        org.supplier_categories = _clean_string_list(payload.supplier_categories, max_len=60)
    if payload.supported_manufacturers is not None:
        org.supported_manufacturers = _clean_string_list(payload.supported_manufacturers, max_len=80)
    if payload.hide_exact_coordinates is not None:
        org.hide_exact_coordinates = payload.hide_exact_coordinates
    if payload.show_public_contact is not None:
        org.show_public_contact = payload.show_public_contact
    if "public_contact_email" in payload.model_fields_set:
        org.public_contact_email = str(payload.public_contact_email) if payload.public_contact_email else None
    if "public_contact_phone" in payload.model_fields_set:
        org.public_contact_phone = payload.public_contact_phone.strip() if payload.public_contact_phone else None

    if org.show_public_contact and not (org.public_contact_email or org.public_contact_phone):
        raise AppException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PUBLIC_CONTACT_MISSING",
            "Provide at least a public_contact_email or public_contact_phone when enabling show_public_contact.",
        )

    db.add(org)
    db.commit()
    db.refresh(org)
    return get_my_supplier_profile(db, current_user)
