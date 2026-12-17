from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part, PartAlias
from app.modules.normalization.rules import (
    build_part_number_compact_key,
    normalize_alias_part_number,
    normalize_manufacturer,
    normalize_part_number,
    strip_manufacturer_prefix,
)
from app.modules.organizations.models import Organization
from app.modules.organizations.schemas import OrganizationPublic
from app.modules.search import repository
from app.modules.search.schemas import (
    CanonicalPartSummary,
    ExactMatchCandidate,
    ExactMatchType,
    ExactPartSearchResult,
    MatchedInventoryListing,
)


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

        # Case A: Query has explicit manufacturer prefix matching Part.manufacturer
        query_stripped = strip_manufacturer_prefix(norm_pn, part.manufacturer)
        # Case B: Canonical part number in DB has manufacturer prefix while query provided bare PN + manufacturer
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
