"""Deterministic normalization rules for industrial part numbers, aliases, and search queries.

This module intentionally has zero dependency on FastAPI request handlers or database sessions
so it can be reused identically by search, compatibility, and inventory import workflows.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, List, Optional

_UNICODE_DASHES_TRANSLATION = str.maketrans(
    {
        "\u2010": "-",  # Hyphen
        "\u2011": "-",  # Non-breaking hyphen
        "\u2012": "-",  # Figure dash
        "\u2013": "-",  # En dash
        "\u2014": "-",  # Em dash
        "\u2015": "-",  # Horizontal bar
        "\u2212": "-",  # Minus sign
        "\ufe58": "-",  # Small em dash
        "\ufe63": "-",  # Small hyphen-minus
        "\uff0d": "-",  # Fullwidth hyphen-minus
        "\u00a0": " ",  # Non-breaking space
        "\u200b": "",   # Zero-width space
        "\u200c": "",   # Zero-width non-joiner
        "\u200d": "",   # Zero-width joiner
        "\ufeff": "",   # BOM / zero-width no-break space
    }
)

_DECIMAL_DOT_SENTINEL = "\x00"
_DECIMAL_DOT_RE = re.compile(r"(?<=\d)\.(?=\d)")
_WHITESPACE_RE = re.compile(r"\s+")
_MULTI_HYPHEN_RE = re.compile(r"-{2,}")


@dataclass(frozen=True)
class NormalizedPartIdentifier:
    """Structured normalization result preserving the original identifier verbatim."""

    original: Optional[str]
    normalized: Optional[str]
    without_manufacturer: Optional[str]
    compact_key: Optional[str]

    @property
    def is_valid(self) -> bool:
        return self.normalized is not None


def _clean_raw_string(value: Any) -> Optional[str]:
    """Safely normalize Unicode, dashes, and outer whitespace for string inputs only."""
    if not isinstance(value, str):
        return None
    normalized = unicodedata.normalize("NFKC", value).translate(_UNICODE_DASHES_TRANSLATION)
    stripped = _WHITESPACE_RE.sub(" ", normalized).strip()
    return stripped or None


def normalize_part_number(value: Any) -> Optional[str]:
    """Normalize an industrial part number deterministically without erasing token boundaries.

    Rules:
    - Non-string, empty, or punctuation-only inputs safely return ``None``.
    - Unicode compatibility forms and dash variants are normalized to ASCII.
    - Alphabetic characters are uppercased.
    - Decimal dots flanked by digits (e.g., ``M12x1.5``, ``25.4``) are preserved.
    - Common separators (spaces, hyphens, underscores, slashes, backslashes, non-decimal dots,
      and delimiter punctuation) are normalized to a single ``-`` between alphanumeric tokens.
    - Token boundaries are preserved so distinct identifiers like ``12-34`` vs ``123-4``,
      ``6205-2RS`` vs ``6205-2RS1``, and ``6205-2RS`` vs ``62052RS`` are never conflated.
    """
    cleaned = _clean_raw_string(value)
    if cleaned is None:
        return None

    upper = cleaned.upper()
    protected = _DECIMAL_DOT_RE.sub(_DECIMAL_DOT_SENTINEL, upper)

    chars: List[str] = []
    for ch in protected:
        if ch == _DECIMAL_DOT_SENTINEL or ch.isalnum():
            chars.append(ch)
        else:
            chars.append("-")

    collapsed = _MULTI_HYPHEN_RE.sub("-", "".join(chars)).strip("-")
    restored = collapsed.replace(_DECIMAL_DOT_SENTINEL, ".")

    if not any(ch.isalnum() for ch in restored):
        return None
    return restored


def normalize_alias_part_number(value: Any) -> Optional[str]:
    """Normalize an alias part number using the canonical part-number normalization rules."""
    return normalize_part_number(value)


def normalize_manufacturer(value: Any) -> Optional[str]:
    """Normalize a manufacturer/OEM name while preserving multi-word spacing."""
    cleaned = _clean_raw_string(value)
    if cleaned is None:
        return None

    upper = cleaned.upper()
    chars: List[str] = []
    for ch in upper:
        if ch.isalnum() or ch in {" ", "-", "&", "."}:
            chars.append(ch)
        else:
            chars.append(" ")

    collapsed = _WHITESPACE_RE.sub(" ", "".join(chars)).strip(" -.")
    if not any(ch.isalnum() for ch in collapsed):
        return None
    return collapsed


def strip_manufacturer_prefix(part_number: Any, manufacturer: Any) -> Optional[str]:
    """Remove an explicitly confirmed manufacturer prefix from a normalized part number.

    Only strips the leading prefix when ``manufacturer`` is explicitly provided and matches
    a complete leading hyphen-delimited prefix (never guesses manufacturer prefixes).
    """
    norm_pn = normalize_part_number(part_number)
    if norm_pn is None:
        return None

    norm_mfg = normalize_part_number(manufacturer)
    if norm_mfg is None:
        return norm_pn

    prefix = f"{norm_mfg}-"
    if norm_pn.startswith(prefix) and len(norm_pn) > len(prefix):
        remainder = norm_pn[len(prefix) :].strip("-")
        if any(ch.isalnum() for ch in remainder):
            return remainder
    return norm_pn


def build_part_number_compact_key(value: Any) -> Optional[str]:
    """Return a separator-free lookup key for candidate generation only.

    WARNING: Do NOT treat two part numbers with equal compact keys (e.g. ``12-34`` and
    ``123-4``) as automatically identical. Use only as a non-authoritative candidate index.
    """
    norm_pn = normalize_part_number(value)
    if norm_pn is None:
        return None
    compact = "".join(ch for ch in norm_pn if ch.isalnum())
    return compact or None


def normalize_part_identifier(
    value: Any,
    *,
    manufacturer: Any = None,
) -> NormalizedPartIdentifier:
    """Return original string alongside normalized, unprefixed, and compact lookup forms."""
    original = value if isinstance(value, str) else None
    normalized = normalize_part_number(value)
    without_mfg = strip_manufacturer_prefix(normalized, manufacturer) if normalized else None
    compact = build_part_number_compact_key(normalized) if normalized else None
    return NormalizedPartIdentifier(
        original=original,
        normalized=normalized,
        without_manufacturer=without_mfg,
        compact_key=compact,
    )


def normalize_search_query(value: Any) -> Optional[str]:
    """Normalize a natural-language or mixed technical search query without over-normalizing prose.

    Rules:
    - Non-string, empty, or punctuation-only inputs safely return ``None``.
    - Normalizes Unicode compatibility characters, dashes, and repeated whitespace.
    - Converts text consistently to lowercase.
    - Preserves decimals (``25.4``) and intra-token ``-`` / ``/`` (``6205-2rs``, ``1/2``).
    - Replaces surrounding punctuation (commas, parentheses, semicolons, etc.) with spaces
      while keeping word separation intact for full-text and fuzzy matching.
    """
    cleaned = _clean_raw_string(value)
    if cleaned is None:
        return None

    lowered = cleaned.lower()
    protected = _DECIMAL_DOT_RE.sub(_DECIMAL_DOT_SENTINEL, lowered)

    # Protect intra-token hyphens and slashes (e.g. 6205-2rs, 3-phase, 1/2)
    sep_sentinel = "\x01"
    slash_sentinel = "\x02"
    chars = list(protected)
    for idx, ch in enumerate(chars):
        prev_alnum = idx > 0 and chars[idx - 1].isalnum()
        next_alnum = idx + 1 < len(chars) and chars[idx + 1].isalnum()
        if prev_alnum and next_alnum:
            if ch == "-":
                chars[idx] = sep_sentinel
            elif ch == "/":
                chars[idx] = slash_sentinel

    out: List[str] = []
    for ch in chars:
        if ch in {_DECIMAL_DOT_SENTINEL, sep_sentinel, slash_sentinel} or ch.isalnum():
            out.append(ch)
        else:
            out.append(" ")

    collapsed = _WHITESPACE_RE.sub(" ", "".join(out)).strip()
    restored = (
        collapsed.replace(_DECIMAL_DOT_SENTINEL, ".")
        .replace(sep_sentinel, "-")
        .replace(slash_sentinel, "/")
    )

    if not any(ch.isalnum() for ch in restored):
        return None
    return restored


def tokenize_search_query(value: Any) -> List[str]:
    """Split a normalized search query into clean search tokens."""
    normalized = normalize_search_query(value)
    if normalized is None:
        return []
    return [tok for tok in normalized.split(" ") if tok]
