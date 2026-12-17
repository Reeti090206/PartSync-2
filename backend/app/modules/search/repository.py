from typing import Iterable, List, Optional, Sequence, Tuple
from uuid import UUID

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.enums import InventoryVerificationStatus, VerificationStatus
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part, PartAlias
from app.modules.organizations.models import Organization


def _sql_compact_alnum(column: ColumnElement[str]) -> ColumnElement[str]:
    """Strip common ASCII separators in SQL for dialect-safe candidate pre-filtering."""
    expr: ColumnElement[str] = func.upper(column)
    for ch in (" ", "-", "_", "/", "\\", ".", ",", ";", ":", "(", ")", "\u00a0", "\u2013", "\u2014"):
        expr = func.replace(expr, ch, "")
    return expr


def fetch_parts_by_compact_candidates(
    db: Session,
    compact_keys: Sequence[str],
) -> List[Part]:
    """Fetch Parts whose canonical_part_number matches any compact key (pre-filter only)."""
    cleaned_keys = [k for k in dict.fromkeys(compact_keys) if k]
    if not cleaned_keys:
        return []

    stmt = (
        select(Part)
        .options(selectinload(Part.aliases))
        .where(_sql_compact_alnum(Part.canonical_part_number).in_(cleaned_keys))
    )
    return list(db.execute(stmt).scalars().unique().all())


def fetch_aliases_by_compact_candidates(
    db: Session,
    compact_keys: Sequence[str],
) -> List[PartAlias]:
    """Fetch PartAliases whose alias_part_number matches any compact key (pre-filter only)."""
    cleaned_keys = [k for k in dict.fromkeys(compact_keys) if k]
    if not cleaned_keys:
        return []

    stmt = (
        select(PartAlias)
        .options(joinedload(PartAlias.part).selectinload(Part.aliases))
        .where(_sql_compact_alnum(PartAlias.alias_part_number).in_(cleaned_keys))
    )
    return list(db.execute(stmt).scalars().unique().all())


def fetch_manufacturer_parts_by_compact_candidates(
    db: Session,
    compact_keys: Sequence[str],
) -> List[Part]:
    """Fetch Parts with an explicit manufacturer whose canonical number matches a candidate key."""
    cleaned_keys = [k for k in dict.fromkeys(compact_keys) if k]
    if not cleaned_keys:
        return []

    stmt = (
        select(Part)
        .options(selectinload(Part.aliases))
        .where(
            Part.manufacturer.is_not(None),
            _sql_compact_alnum(Part.canonical_part_number).in_(cleaned_keys),
        )
    )
    return list(db.execute(stmt).scalars().unique().all())


def fetch_manufacturer_aliases_by_compact_candidates(
    db: Session,
    compact_keys: Sequence[str],
) -> List[PartAlias]:
    """Fetch PartAliases whose owning Part has an explicit manufacturer."""
    cleaned_keys = [k for k in dict.fromkeys(compact_keys) if k]
    if not cleaned_keys:
        return []

    stmt = (
        select(PartAlias)
        .join(PartAlias.part)
        .options(joinedload(PartAlias.part).selectinload(Part.aliases))
        .where(
            Part.manufacturer.is_not(None),
            _sql_compact_alnum(PartAlias.alias_part_number).in_(cleaned_keys),
        )
    )
    return list(db.execute(stmt).scalars().unique().all())


def fetch_visible_inventory_for_parts(
    db: Session,
    part_ids: Iterable[UUID],
    *,
    caller_org_id: Optional[UUID] = None,
    in_stock_only: bool = True,
    include_own_unverified: bool = False,
) -> List[Tuple[Inventory, Organization]]:
    """Load verified inventory listings (plus caller's own unverified listings only if requested).

    Cross-organization visibility strictly requires BOTH:
    - Organization.verification_status == VERIFIED
    - Inventory.verification_status == VERIFIED
    """
    ids = list(dict.fromkeys(part_ids))
    if not ids:
        return []

    verified_clause = (
        (Organization.verification_status == VerificationStatus.VERIFIED)
        & (Inventory.verification_status == InventoryVerificationStatus.VERIFIED)
    )

    stmt = (
        select(Inventory, Organization)
        .join(Organization, Inventory.organization_id == Organization.id)
        .where(Inventory.part_id.in_(ids))
    )

    if include_own_unverified and caller_org_id is not None:
        stmt = stmt.where(or_(verified_clause, Inventory.organization_id == caller_org_id))
    else:
        stmt = stmt.where(verified_clause)

    if in_stock_only:
        stmt = stmt.where((Inventory.available_quantity - Inventory.reserved_quantity) > 0)

    stmt = stmt.order_by(
        (Inventory.available_quantity - Inventory.reserved_quantity).desc(),
        Inventory.last_verified_at.desc(),
        Inventory.id.asc(),
    )
    return [(row[0], row[1]) for row in db.execute(stmt).all()]
