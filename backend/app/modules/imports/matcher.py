"""Phase 4 search-engine integration for safe canonical part resolution during imports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ImportMatchStatus, ImportRowValidationStatus
from app.modules.normalization.attributes import extract_technical_attributes
from app.modules.normalization.models import Part
from app.modules.normalization.rules import normalize_manufacturer, normalize_part_number
from app.modules.search.schemas import ExactMatchType
from app.modules.search.service import find_exact_part_matches, search_parts


@dataclass
class PartResolutionResult:
    """Outcome of resolving an import row against canonical Part identities."""

    match_status: ImportMatchStatus
    matched_part_id: Optional[UUID] = None
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    explanation: str = ""
    requires_manual_review: bool = False


def _serialize_exact_candidate(candidate: Any, score: float = 1.0) -> Dict[str, Any]:
    part = candidate.part
    return {
        "part_id": str(part.id),
        "canonical_part_number": part.canonical_part_number,
        "name": part.name,
        "category": part.category,
        "manufacturer": part.manufacturer,
        "match_type": candidate.match_type.value,
        "relevance_score": score,
        "explanation": candidate.explanation,
    }


def resolve_import_row_part(
    db: Session,
    *,
    raw_part_number: Optional[str],
    raw_name: Optional[str],
    raw_manufacturer: Optional[str],
    category: Optional[str],
    caller_org_id: Optional[UUID] = None,
    extracted_specs: Optional[Dict[str, Any]] = None,
) -> PartResolutionResult:
    """Resolve an import row against canonical Parts using Phase 4 rules strictly.

    Rules:
    - Authoritative matches ONLY via Exact Canonical, Registered Alias, or explicit Manufacturer-Qualified.
    - Ambiguous exact matches -> AMBIGUOUS + requires_manual_review (never picks one silently).
    - Fuzzy / full-text matches -> surfaced ONLY as candidate suggestions (requires_manual_review = True).
    - No match -> UNMATCHED + requires_manual_review (explicit creation approval needed).
    """
    norm_pn = normalize_part_number(raw_part_number)
    if norm_pn is None:
        return PartResolutionResult(
            match_status=ImportMatchStatus.UNMATCHED,
            matched_part_id=None,
            candidates=[],
            explanation="No valid normalized part number available for canonical lookup.",
            requires_manual_review=True,
        )

    # 1–3. Authoritative Phase 4 Exact Matching
    exact = find_exact_part_matches(
        db,
        raw_part_number,
        manufacturer=raw_manufacturer,
        caller_org_id=caller_org_id,
        in_stock_only=False,
        include_own_unverified=False,
    )

    if exact.match_type == ExactMatchType.AMBIGUOUS and len(exact.matches) > 1:
        return PartResolutionResult(
            match_status=ImportMatchStatus.AMBIGUOUS,
            matched_part_id=None,
            candidates=[_serialize_exact_candidate(m, score=1.0) for m in exact.matches[:5]],
            explanation=exact.explanation,
            requires_manual_review=True,
        )

    if len(exact.matches) == 1 and exact.match_type in (
        ExactMatchType.CANONICAL_PART_NUMBER,
        ExactMatchType.REGISTERED_ALIAS,
        ExactMatchType.MANUFACTURER_QUALIFIED,
    ):
        winner = exact.matches[0]
        status_map = {
            ExactMatchType.CANONICAL_PART_NUMBER: ImportMatchStatus.EXACT_CANONICAL,
            ExactMatchType.REGISTERED_ALIAS: ImportMatchStatus.EXACT_ALIAS,
            ExactMatchType.MANUFACTURER_QUALIFIED: ImportMatchStatus.EXACT_MANUFACTURER,
        }
        return PartResolutionResult(
            match_status=status_map[exact.match_type],
            matched_part_id=winner.part.id,
            candidates=[_serialize_exact_candidate(winner, score=1.0)],
            explanation=winner.explanation,
            requires_manual_review=False,
        )

    # 4. Candidate discovery ONLY via Phase 4 Hybrid Search (never auto-links fuzzy)
    search_query_parts = [p for p in (raw_part_number, raw_name) if isinstance(p, str) and p.strip()]
    discovery_query = " ".join(search_query_parts)

    target_specs_obj = None
    if extracted_specs:
        target_specs_obj = extract_technical_attributes(
            name=raw_name,
            canonical_part_number=raw_part_number,
            manufacturer=raw_manufacturer,
            category=category,
            specs=extracted_specs,
        )

    discovered_candidates: List[Dict[str, Any]] = []
    seen_ids: set[UUID] = set()

    # Query PN first, then full description/name if needed
    for q in dict.fromkeys(q_str for q_str in (raw_part_number, discovery_query) if q_str):
        search_res = search_parts(
            db,
            q,
            manufacturer=None,  # allow cross-OEM discovery suggestions so user can inspect differences
            category=None,
            caller_org_id=caller_org_id,
            in_stock_only=False,
            only_with_stock=False,
            page=1,
            page_size=5,
            target_specs=target_specs_obj,
        )
        for item in search_res.items:
            if item.part.id in seen_ids:
                continue
            seen_ids.add(item.part.id)
            discovered_candidates.append(
                {
                    "part_id": str(item.part.id),
                    "canonical_part_number": item.part.canonical_part_number,
                    "name": item.part.name,
                    "category": item.part.category,
                    "manufacturer": item.part.manufacturer,
                    "match_type": item.match_tier.value,
                    "relevance_score": item.relevance_score,
                    "compatibility_classification": item.compatibility_classification.value,
                    "explanation": item.explanation,
                }
            )
            if len(discovered_candidates) >= 5:
                break
        if len(discovered_candidates) >= 5:
            break

    if discovered_candidates:
        return PartResolutionResult(
            match_status=ImportMatchStatus.FUZZY_CANDIDATES,
            matched_part_id=None,
            candidates=discovered_candidates,
            explanation=(
                f"No exact canonical or alias match found for '{norm_pn}'. "
                f"Surfaced {len(discovered_candidates)} discovery candidate(s) for manual review; "
                "fuzzy matches are never auto-linked."
            ),
            requires_manual_review=True,
        )

    return PartResolutionResult(
        match_status=ImportMatchStatus.UNMATCHED,
        matched_part_id=None,
        candidates=[],
        explanation=(
            f"No matching canonical Part or candidate found for '{norm_pn}'. "
            "Requires manual selection or explicit approval to create a new canonical Part."
        ),
        requires_manual_review=True,
    )


def create_canonical_part_safely(
    db: Session,
    *,
    raw_part_number: str,
    name: str,
    category: Optional[str],
    manufacturer: Optional[str],
    description: Optional[str] = None,
    specs: Optional[Dict[str, Any]] = None,
    is_synthetic: bool = False,
) -> Tuple[Part, bool]:
    """Safely obtain or create a canonical Part without duplicating existing parts or aliases.

    Returns ``(part, was_created)``.
    """
    norm_pn = normalize_part_number(raw_part_number)
    if norm_pn is None:
        raise ValueError("Cannot create a canonical part from an invalid part number.")

    norm_mfg = normalize_manufacturer(manufacturer)

    # 1. Authoritative duplicate guard: exact canonical or registered alias
    exact = find_exact_part_matches(
        db,
        norm_pn,
        manufacturer=norm_mfg,
        in_stock_only=False,
        include_own_unverified=False,
    )
    if len(exact.matches) >= 1 and exact.match_type in (
        ExactMatchType.CANONICAL_PART_NUMBER,
        ExactMatchType.REGISTERED_ALIAS,
        ExactMatchType.MANUFACTURER_QUALIFIED,
    ):
        existing = db.execute(select(Part).where(Part.id == exact.matches[0].part.id)).scalar_one()
        return existing, False

    # 2. Direct canonical_part_number guard (regardless of manufacturer filter)
    existing_by_pn = db.execute(
        select(Part).where(Part.canonical_part_number == norm_pn)
    ).scalar_one_or_none()
    if existing_by_pn is not None:
        return existing_by_pn, False

    clean_specs: Dict[str, Any] = {}
    if isinstance(specs, dict):
        # Store only verified non-ambiguous extracted scalars
        for key, val in specs.items():
            if key in ("ambiguous_values", "attributes", "source_texts"):
                continue
            if val is not None and val != {}:
                clean_specs[key] = val

    new_part = Part(
        id=uuid4(),
        canonical_part_number=norm_pn[:120],
        name=name.strip()[:255],
        category=(category or "Uncategorized").strip()[:100],
        manufacturer=norm_mfg[:120] if norm_mfg else None,
        description=description.strip() if description and description.strip() else name.strip(),
        specs=clean_specs,
        is_synthetic=is_synthetic,
    )
    db.add(new_part)
    db.flush()
    return new_part, True
