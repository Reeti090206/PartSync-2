from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple
from uuid import UUID

from sqlalchemy import ColumnElement, func, literal, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.enums import InventoryVerificationStatus, VerificationStatus
from app.modules.inventory.models import Inventory
from app.modules.normalization.models import Part, PartAlias
from app.modules.normalization.rules import normalize_manufacturer, normalize_search_query
from app.modules.organizations.models import Organization


@dataclass(frozen=True)
class TextCandidateRow:
    """Raw repository candidate row carrying database-computed text/trigram signals."""

    part: Part
    fts_rank: float = 0.0
    name_similarity: float = 0.0
    part_number_similarity: float = 0.0
    manufacturer_similarity: float = 0.0
    description_similarity: float = 0.0
    alias_similarity: float = 0.0
    matched_fields: Tuple[str, ...] = ()


def get_dialect_name(db: Session) -> str:
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else "unknown"


def fetch_parts_by_ids(
    db: Session,
    part_ids: Iterable[UUID],
) -> Dict[UUID, Part]:
    """Batch-load canonical Parts with aliases by UUID (zero N+1 queries)."""
    ids = list(dict.fromkeys(part_ids))
    if not ids:
        return {}
    stmt = (
        select(Part)
        .options(selectinload(Part.aliases))
        .where(Part.id.in_(ids))
    )
    parts = db.execute(stmt).scalars().unique().all()
    return {part.id: part for part in parts}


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


def _apply_common_part_filters(
    stmt,
    *,
    exclude_part_ids: Optional[Set[UUID]] = None,
    category: Optional[str] = None,
    norm_mfg: Optional[str] = None,
):
    if exclude_part_ids:
        stmt = stmt.where(Part.id.not_in(list(exclude_part_ids)))
    if category and category.strip():
        stmt = stmt.where(func.lower(Part.category) == category.strip().lower())
    if norm_mfg is not None:
        stmt = stmt.where(Part.manufacturer.is_not(None))
    return stmt


def _filter_by_normalized_manufacturer(
    rows: List[TextCandidateRow],
    norm_mfg: Optional[str],
) -> List[TextCandidateRow]:
    if norm_mfg is None:
        return rows
    return [r for r in rows if normalize_manufacturer(r.part.manufacturer) == norm_mfg]


def fetch_full_text_candidates_pg(
    db: Session,
    norm_query: str,
    *,
    exclude_part_ids: Optional[Set[UUID]] = None,
    category: Optional[str] = None,
    norm_mfg: Optional[str] = None,
    limit: int = 200,
) -> List[TextCandidateRow]:
    """Execute PostgreSQL native Full-Text Search using search_vector, manufacturer, and aliases."""
    ts_query = func.plainto_tsquery("english", norm_query)
    mfg_vector = func.to_tsvector("english", func.coalesce(Part.manufacturer, ""))
    alias_text = func.concat(
        func.coalesce(PartAlias.alias_part_number, ""),
        " ",
        func.coalesce(PartAlias.alias_description, ""),
    )
    alias_vector = func.to_tsvector("english", alias_text)

    alias_fts_subq = (
        select(
            PartAlias.part_id.label("part_id"),
            func.max(func.ts_rank_cd(alias_vector, ts_query)).label("alias_rank"),
        )
        .where(alias_vector.op("@@")(ts_query))
        .group_by(PartAlias.part_id)
        .subquery()
    )

    part_rank_expr = func.ts_rank_cd(Part.search_vector, ts_query)
    mfg_rank_expr = func.ts_rank_cd(mfg_vector, ts_query)
    alias_rank_expr = func.coalesce(alias_fts_subq.c.alias_rank, 0.0)
    combined_rank = (part_rank_expr + (mfg_rank_expr * 1.1) + (alias_rank_expr * 0.9)).label("fts_score")

    stmt = (
        select(
            Part,
            part_rank_expr.label("part_rank"),
            mfg_rank_expr.label("mfg_rank"),
            alias_rank_expr.label("alias_rank"),
            combined_rank,
        )
        .outerjoin(alias_fts_subq, alias_fts_subq.c.part_id == Part.id)
        .options(selectinload(Part.aliases))
        .where(
            or_(
                Part.search_vector.op("@@")(ts_query),
                mfg_vector.op("@@")(ts_query),
                alias_fts_subq.c.part_id.is_not(None),
            )
        )
    )
    stmt = _apply_common_part_filters(
        stmt, exclude_part_ids=exclude_part_ids, category=category, norm_mfg=norm_mfg
    )
    stmt = stmt.order_by(combined_rank.desc(), Part.canonical_part_number.asc()).limit(limit)

    results: List[TextCandidateRow] = []
    for part, part_rank, mfg_rank, alias_rank, total_score in db.execute(stmt).all():
        fields: List[str] = []
        if float(part_rank or 0.0) > 0:
            fields.append("part_text")
        if float(mfg_rank or 0.0) > 0:
            fields.append("manufacturer")
        if float(alias_rank or 0.0) > 0:
            fields.append("alias")
        results.append(
            TextCandidateRow(
                part=part,
                fts_rank=float(total_score or 0.0),
                manufacturer_similarity=1.0 if float(mfg_rank or 0.0) > 0 else 0.0,
                alias_similarity=1.0 if float(alias_rank or 0.0) > 0 else 0.0,
                matched_fields=tuple(fields),
            )
        )
    return _filter_by_normalized_manufacturer(results, norm_mfg)


def fetch_fuzzy_candidates_pg(
    db: Session,
    norm_query: str,
    pn_query: str,
    *,
    trigram_threshold: float = 0.25,
    word_similarity_threshold: float = 0.45,
    exclude_part_ids: Optional[Set[UUID]] = None,
    category: Optional[str] = None,
    norm_mfg: Optional[str] = None,
    limit: int = 200,
) -> List[TextCandidateRow]:
    """Execute PostgreSQL pg_trgm similarity search leveraging GIN gin_trgm_ops indexes."""
    db.execute(select(func.set_config("pg_trgm.similarity_threshold", str(trigram_threshold), True)))
    db.execute(
        select(func.set_config("pg_trgm.word_similarity_threshold", str(word_similarity_threshold), True))
    )

    name_sim_expr = func.coalesce(
        func.greatest(
            func.similarity(Part.name, norm_query),
            func.word_similarity(norm_query, Part.name),
        ),
        0.0,
    )
    pn_sim_expr = func.coalesce(func.similarity(Part.canonical_part_number, pn_query), 0.0)
    desc_sim_expr = func.coalesce(
        func.greatest(
            func.similarity(Part.description, norm_query),
            func.word_similarity(norm_query, Part.description),
        ),
        0.0,
    )
    mfg_sim_expr = func.coalesce(
        func.greatest(
            func.similarity(Part.manufacturer, norm_query),
            func.word_similarity(norm_query, Part.manufacturer),
        ),
        0.0,
    )

    alias_pn_sim = func.coalesce(func.similarity(PartAlias.alias_part_number, pn_query), 0.0)
    alias_desc_sim = func.coalesce(
        func.greatest(
            func.similarity(PartAlias.alias_description, norm_query),
            func.word_similarity(norm_query, PartAlias.alias_description),
        ),
        0.0,
    )

    alias_trgm_subq = (
        select(
            PartAlias.part_id.label("part_id"),
            func.max(func.greatest(alias_pn_sim, alias_desc_sim)).label("alias_sim"),
        )
        .where(
            or_(
                PartAlias.alias_part_number.op("%")(pn_query),
                PartAlias.alias_description.op("%")(norm_query),
                literal(norm_query).op("<%")(PartAlias.alias_description),
            )
        )
        .group_by(PartAlias.part_id)
        .subquery()
    )

    alias_sim_expr = func.coalesce(alias_trgm_subq.c.alias_sim, 0.0)
    best_sim = func.greatest(
        name_sim_expr,
        pn_sim_expr,
        desc_sim_expr,
        mfg_sim_expr,
        alias_sim_expr,
    ).label("best_sim")

    stmt = (
        select(
            Part,
            name_sim_expr.label("name_sim"),
            pn_sim_expr.label("pn_sim"),
            desc_sim_expr.label("desc_sim"),
            mfg_sim_expr.label("mfg_sim"),
            alias_sim_expr.label("alias_sim"),
            best_sim,
        )
        .outerjoin(alias_trgm_subq, alias_trgm_subq.c.part_id == Part.id)
        .options(selectinload(Part.aliases))
        .where(
            or_(
                Part.name.op("%")(norm_query),
                literal(norm_query).op("<%")(Part.name),
                Part.canonical_part_number.op("%")(pn_query),
                Part.description.op("%")(norm_query),
                literal(norm_query).op("<%")(Part.description),
                Part.manufacturer.op("%")(norm_query),
                literal(norm_query).op("<%")(Part.manufacturer),
                alias_trgm_subq.c.part_id.is_not(None),
            )
        )
    )
    stmt = _apply_common_part_filters(
        stmt, exclude_part_ids=exclude_part_ids, category=category, norm_mfg=norm_mfg
    )
    stmt = stmt.order_by(best_sim.desc(), Part.canonical_part_number.asc()).limit(limit)

    results: List[TextCandidateRow] = []
    for part, name_s, pn_s, desc_s, mfg_s, alias_s, _best in db.execute(stmt).all():
        fields: List[str] = []
        if float(name_s or 0.0) >= trigram_threshold:
            fields.append("name")
        if float(pn_s or 0.0) >= trigram_threshold:
            fields.append("canonical_part_number")
        if float(mfg_s or 0.0) >= trigram_threshold:
            fields.append("manufacturer")
        if float(desc_s or 0.0) >= trigram_threshold:
            fields.append("description")
        if float(alias_s or 0.0) >= trigram_threshold:
            fields.append("alias")
        results.append(
            TextCandidateRow(
                part=part,
                name_similarity=float(name_s or 0.0),
                part_number_similarity=float(pn_s or 0.0),
                manufacturer_similarity=float(mfg_s or 0.0),
                description_similarity=float(desc_s or 0.0),
                alias_similarity=float(alias_s or 0.0),
                matched_fields=tuple(fields),
            )
        )
    return _filter_by_normalized_manufacturer(results, norm_mfg)


# ---------------------------------------------------------------------------
# SQLite test-fallback helpers (for local unit/API tests only; does NOT
# substitute for PostgreSQL GIN / tsvector / pg_trgm integration validation).
# ---------------------------------------------------------------------------


def _trigrams(text: str) -> Set[str]:
    cleaned = normalize_search_query(text)
    if not cleaned:
        return set()
    padded = f"  {cleaned} "
    return {padded[i : i + 3] for i in range(max(0, len(padded) - 2))}


def _trigram_similarity(a: str, b: str) -> float:
    ta = _trigrams(a)
    tb = _trigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _word_trigram_similarity(query: str, target: str) -> float:
    norm_q = normalize_search_query(query)
    norm_t = normalize_search_query(target)
    if not norm_q or not norm_t:
        return 0.0
    q_words = norm_q.split()
    t_words = norm_t.split()
    if len(t_words) <= len(q_words):
        return _trigram_similarity(norm_q, norm_t)
    best = _trigram_similarity(norm_q, norm_t)
    win = len(q_words)
    for start in range(len(t_words) - win + 1):
        span = " ".join(t_words[start : start + win])
        sim = _trigram_similarity(norm_q, span)
        if sim > best:
            best = sim
    return best


def fetch_full_text_candidates_sqlite(
    db: Session,
    tokens: Sequence[str],
    *,
    exclude_part_ids: Optional[Set[UUID]] = None,
    category: Optional[str] = None,
    norm_mfg: Optional[str] = None,
    limit: int = 200,
) -> List[TextCandidateRow]:
    """SQLite-only token matching fallback for unit tests (non-PostgreSQL)."""
    if not tokens:
        return []

    alias_match_subq = (
        select(PartAlias.part_id)
        .where(
            or_(
                *[
                    or_(
                        func.lower(PartAlias.alias_part_number).like(f"%{tok}%"),
                        func.lower(func.coalesce(PartAlias.alias_description, "")).like(f"%{tok}%"),
                    )
                    for tok in tokens
                ]
            )
        )
        .distinct()
    )

    token_clauses = []
    for tok in tokens:
        pattern = f"%{tok}%"
        token_clauses.append(
            or_(
                func.lower(Part.canonical_part_number).like(pattern),
                func.lower(Part.name).like(pattern),
                func.lower(Part.category).like(pattern),
                func.lower(func.coalesce(Part.description, "")).like(pattern),
                func.lower(func.coalesce(Part.manufacturer, "")).like(pattern),
                Part.id.in_(alias_match_subq),
            )
        )

    stmt = select(Part).options(selectinload(Part.aliases)).where(or_(*token_clauses))
    stmt = _apply_common_part_filters(
        stmt, exclude_part_ids=exclude_part_ids, category=category, norm_mfg=norm_mfg
    )
    stmt = stmt.order_by(Part.canonical_part_number.asc()).limit(limit)
    parts = list(db.execute(stmt).scalars().unique().all())

    results: List[TextCandidateRow] = []
    token_count = len(tokens)
    for part in parts:
        part_text = f"{part.canonical_part_number} {part.name} {part.category} {part.description or ''}".lower()
        mfg_text = (part.manufacturer or "").lower()
        alias_text = " ".join(
            f"{a.alias_part_number} {a.alias_description or ''}".lower() for a in part.aliases
        )

        matched_tokens = 0
        fields: Set[str] = set()
        mfg_hits = 0
        alias_hits = 0
        for tok in tokens:
            hit = False
            if tok in part_text:
                fields.add("part_text")
                hit = True
            if tok in mfg_text:
                fields.add("manufacturer")
                mfg_hits += 1
                hit = True
            if tok in alias_text:
                fields.add("alias")
                alias_hits += 1
                hit = True
            if hit:
                matched_tokens += 1

        # Require full token match for single/two-token queries, or >= 50% token match for longer prose
        min_required = token_count if token_count <= 2 else max(2, (token_count + 1) // 2)
        if matched_tokens < min_required:
            continue

        coverage = matched_tokens / token_count
        results.append(
            TextCandidateRow(
                part=part,
                fts_rank=coverage,
                manufacturer_similarity=(mfg_hits / token_count) if mfg_hits else 0.0,
                alias_similarity=(alias_hits / token_count) if alias_hits else 0.0,
                matched_fields=tuple(sorted(fields)),
            )
        )

    return _filter_by_normalized_manufacturer(results, norm_mfg)


def fetch_fuzzy_candidates_sqlite(
    db: Session,
    norm_query: str,
    pn_query: str,
    *,
    trigram_threshold: float = 0.25,
    word_similarity_threshold: float = 0.45,
    exclude_part_ids: Optional[Set[UUID]] = None,
    category: Optional[str] = None,
    norm_mfg: Optional[str] = None,
    limit: int = 200,
) -> List[TextCandidateRow]:
    """SQLite-only trigram similarity fallback for unit tests (non-PostgreSQL)."""
    stmt = select(Part).options(selectinload(Part.aliases))
    stmt = _apply_common_part_filters(
        stmt, exclude_part_ids=exclude_part_ids, category=category, norm_mfg=norm_mfg
    )
    stmt = stmt.order_by(Part.canonical_part_number.asc()).limit(limit)
    parts = list(db.execute(stmt).scalars().unique().all())

    results: List[TextCandidateRow] = []
    for part in parts:
        name_sim = max(
            _trigram_similarity(part.name, norm_query),
            _word_trigram_similarity(norm_query, part.name),
        )
        pn_sim = _trigram_similarity(part.canonical_part_number, pn_query)
        desc_sim = (
            max(
                _trigram_similarity(part.description, norm_query),
                _word_trigram_similarity(norm_query, part.description),
            )
            if part.description
            else 0.0
        )
        mfg_sim = (
            max(
                _trigram_similarity(part.manufacturer, norm_query),
                _word_trigram_similarity(norm_query, part.manufacturer),
            )
            if part.manufacturer
            else 0.0
        )
        alias_sim = 0.0
        for alias in part.aliases:
            s_pn = _trigram_similarity(alias.alias_part_number, pn_query)
            s_desc = (
                max(
                    _trigram_similarity(alias.alias_description, norm_query),
                    _word_trigram_similarity(norm_query, alias.alias_description),
                )
                if alias.alias_description
                else 0.0
            )
            alias_sim = max(alias_sim, s_pn, s_desc)

        best_full = max(
            _trigram_similarity(part.name, norm_query),
            pn_sim,
            _trigram_similarity(part.description or "", norm_query),
            _trigram_similarity(part.manufacturer or "", norm_query),
        )
        best_word = max(
            _word_trigram_similarity(norm_query, part.name),
            _word_trigram_similarity(norm_query, part.description or ""),
            _word_trigram_similarity(norm_query, part.manufacturer or ""),
        )

        if best_full < trigram_threshold and best_word < word_similarity_threshold and alias_sim < trigram_threshold:
            continue

        fields: List[str] = []
        if name_sim >= trigram_threshold:
            fields.append("name")
        if pn_sim >= trigram_threshold:
            fields.append("canonical_part_number")
        if mfg_sim >= trigram_threshold:
            fields.append("manufacturer")
        if desc_sim >= trigram_threshold:
            fields.append("description")
        if alias_sim >= trigram_threshold:
            fields.append("alias")

        results.append(
            TextCandidateRow(
                part=part,
                name_similarity=name_sim,
                part_number_similarity=pn_sim,
                manufacturer_similarity=mfg_sim,
                description_similarity=desc_sim,
                alias_similarity=alias_sim,
                matched_fields=tuple(fields),
            )
        )

    return _filter_by_normalized_manufacturer(results, norm_mfg)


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
