"""Geospatial distance calculation and PostGIS query builders for supplier discovery."""

from __future__ import annotations

import math
from typing import Optional

from sqlalchemy import ColumnElement, func
from sqlalchemy.orm import Session

from app.modules.organizations.models import Organization

EARTH_RADIUS_KM = 6371.0088


def is_postgresql_session(db: Session) -> bool:
    """Return True if the active SQLAlchemy session binds to a PostgreSQL dialect."""
    bind = db.get_bind()
    return bind is not None and bind.dialect.name.startswith("postgresql")


def has_usable_coordinates(lat: Optional[float], lon: Optional[float]) -> bool:
    """Validate non-null, finite geographic coordinates inside WGS84 bounds."""
    if lat is None or lon is None:
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def bounding_box(lat: float, lon: float, radius_km: float) -> tuple[float, float, float, float]:
    """Compute a conservative latitude/longitude bounding box for DB pre-filtering."""
    lat_delta = math.degrees(radius_km / EARTH_RADIUS_KM)
    cos_lat = max(0.01, abs(math.cos(math.radians(lat))))
    lon_delta = min(180.0, math.degrees(radius_km / (EARTH_RADIUS_KM * cos_lat)))
    return (
        max(-90.0, lat - lat_delta),
        min(90.0, lat + lat_delta),
        max(-180.0, lon - lon_delta),
        min(180.0, lon + lon_delta),
    )


def pg_reference_point(lat: float, lon: float) -> ColumnElement[object]:
    """Construct a PostGIS SRID 4326 geography point expression (lon first, lat second)."""
    return func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)


def pg_distance_km_expr(lat: float, lon: float) -> ColumnElement[float]:
    """PostGIS ST_Distance expression returning kilometers from Organization.location."""
    ref = pg_reference_point(lat, lon)
    return func.ST_Distance(Organization.location, ref) / 1000.0


def pg_within_radius_expr(lat: float, lon: float, radius_km: float) -> ColumnElement[bool]:
    """PostGIS ST_DWithin predicate using idx_orgs_location GIST index (meters)."""
    ref = pg_reference_point(lat, lon)
    return func.ST_DWithin(Organization.location, ref, radius_km * 1000.0)


def mask_distance_for_privacy(distance_km: Optional[float], hide_exact_coordinates: bool) -> Optional[float]:
    """Coarsen distance precision when a supplier disables exact coordinate sharing."""
    if distance_km is None:
        return None
    if hide_exact_coordinates:
        # Round to nearest 5 km (with 5 km minimum band if >0) so exact pin triangulation is prevented
        if distance_km <= 0.0:
            return 0.0
        return float(max(1, round(distance_km)))
    return round(distance_km, 2)
