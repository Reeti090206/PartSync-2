# PartSync — Explainable Search Ranking

**Modules:** `backend/app/modules/search/ranking.py`, `schemas.py`, `service.py`  
**Scope:** Checkpoint 4.7 — Configurable, explainable multi-signal ranking with separated dimensions and compatibility safety guarantees.

---

## 1. Ranking Signals & Default Weights (`RankingConfig`)

| Signal | Config Weight | Description |
|---|---|---|
| `exact_identifier_match` | `0.35` | `CANONICAL_PART_NUMBER` (`×1.00`), `REGISTERED_ALIAS` (`×0.90`), `MANUFACTURER_QUALIFIED` (`×0.85`), else `0.0`. |
| `full_text_relevance` | `0.20` | Normalized PostgreSQL `ts_rank_cd` (or SQLite fallback rank) when tier is `FULL_TEXT`. |
| `fuzzy_similarity` | `0.14` | Maximum `pg_trgm` field similarity across name, part number, manufacturer, description, and alias when tier is `FUZZY`. |
| `technical_attribute_similarity` | `0.15` | Normalized ratio of matching engineering attributes from Checkpoint 4.6 (`0.0` when `INCOMPATIBLE` or no specs compared). |
| `compatibility_classification` | `0.12` | `EXACT` (`1.00`), `POTENTIAL_ALTERNATIVE` (`0.70`), `RELATED` (`0.30`), `INCOMPATIBLE` (`0.00`). |
| `manufacturer_match` | `0.06` | Exact normalized OEM match against filter, target, or extracted query OEM. |
| `inventory_availability` | `0.07` | Log-scaled visible verified free quantity `min(1, ln(1+qty)/ln(1+20))` (`0.0` when out of stock). |
| `inventory_freshness` | `0.05` | `1.0` if verified `<= 7` days ago, linear decay to `0.1` at `>= 90` days (`0.0` when `total_free_quantity == 0`). |
| `incompatible_penalty` | `-0.40` | Applied when `compatibility_classification == INCOMPATIBLE`; also demotes sort group below all valid items. |

---

## 2. Score Calculation & Non-Probability Guarantee

`max_positive_weight = exact_match_weight + max(full_text_weight, fuzzy_similarity_weight) + technical_attribute_weight + compatibility_weight + manufacturer_match_weight + inventory_availability_weight + inventory_freshness_weight` (`1.00` by default).

`final_score = clamp((sum(positive_contributions) / max_positive_weight) - penalty_if_incompatible, 0.0, 1.0)`.

**Critical Distinction:** Every `SearchRankingBreakdown` sets `is_probability = False` and documents that `final_score` is strictly a deterministic weighted relevance heuristic — **not** a probability of mechanical/electrical interchangeability.

---

## 3. Priority, Compatibility & Missing-Data Rules

- **Strict Ordering:** Sort key enforces `(exact_tier_group, compatibility_sort_order, -final_score, priority_rank, -total_free_quantity, canonical_part_number, id)`.
  1. Valid exact matches (`CANONICAL_PART_NUMBER` < `REGISTERED_ALIAS` < `MANUFACTURER_QUALIFIED`) always precede all FTS and fuzzy results.
  2. Any `INCOMPATIBLE` candidate is forced into `exact_tier_group = 4` (below all `EXACT`, `POTENTIAL_ALTERNATIVE`, and `RELATED` results) and marked `is_valid_alternative = False`, even if textual similarity or inventory quantity is high.
- **Separated Dimensions (`SeparatedSearchDimensions`):** `search_relevance`, `technical_compatibility`, `stock_availability`, `distance_km`, `unit_price`, and `delivery_estimate` are kept distinct. `distance_km` and `delivery_estimate` remain `None` until geospatial/logistics phases are built; conflicting supplier prices are never averaged or fabricated.
- **Missing Data:** Out-of-stock or unverified inventory contributes `0.0` to availability/freshness and records explicit negative signals. Missing query attributes default compatibility to `RELATED` (`requires_engineering_validation = True`) rather than assuming safety.
- **Performance:** All SQL retrieval limits (`max_fts_candidates`, `max_fuzzy_candidates`) remain bounded in SQL, and visible inventory is loaded via a single batched `fetch_visible_inventory_for_parts(...)` `IN` query (zero N+1 queries).
