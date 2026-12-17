"""Technical compatibility classification module for PartSync."""

from app.modules.compatibility.schemas import (
    AmbiguousSpecFinding,
    CompatibilityClassification,
    CompatibilityConfidence,
    CompatibilityConfig,
    CompatibilityResult,
    ConflictSeverity,
    ConflictingAttribute,
    MatchingAttribute,
    MissingAttribute,
)
from app.modules.compatibility.service import classify_compatibility, compare_parts

__all__ = [
    "AmbiguousSpecFinding",
    "CompatibilityClassification",
    "CompatibilityConfidence",
    "CompatibilityConfig",
    "CompatibilityResult",
    "ConflictSeverity",
    "ConflictingAttribute",
    "MatchingAttribute",
    "MissingAttribute",
    "classify_compatibility",
    "compare_parts",
]
