from enum import Enum
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field

from app.modules.normalization.attributes import ExtractedTechnicalSpecs


class CompatibilityClassification(str, Enum):
    """Engineering compatibility tier for a candidate part against a target part."""

    EXACT = "EXACT"
    POTENTIAL_ALTERNATIVE = "POTENTIAL_ALTERNATIVE"
    RELATED = "RELATED"
    INCOMPATIBLE = "INCOMPATIBLE"


class ConflictSeverity(str, Enum):
    """Severity of a detected specification conflict."""

    CRITICAL = "CRITICAL"
    WARNING = "WARNING"


class CompatibilityConfidence(str, Enum):
    """Evidence confidence backing a compatibility classification."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class CompatibilityConfig(BaseModel):
    """Configurable attribute-comparison tolerances (all default to zero — never invented)."""

    dimension_tolerance_mm: float = Field(default=0.0, ge=0.0)
    voltage_tolerance_ratio: float = Field(default=0.0, ge=0.0, le=0.5)
    power_tolerance_ratio: float = Field(default=0.0, ge=0.0, le=0.5)
    current_tolerance_ratio: float = Field(default=0.0, ge=0.0, le=0.5)
    frequency_tolerance_hz: float = Field(default=0.0, ge=0.0)
    pressure_tolerance_ratio: float = Field(default=0.0, ge=0.0, le=0.5)
    speed_rpm_tolerance_ratio: float = Field(default=0.0, ge=0.0, le=0.5)
    min_exact_verified_attributes: int = Field(default=3, ge=1)
    min_alternative_matching_attributes: int = Field(default=2, ge=1)


class MatchingAttribute(BaseModel):
    """Normalized attribute verified equal (within configured tolerance, if any)."""

    attribute: str
    target_value: Any
    candidate_value: Any
    unit: Optional[str] = None
    target_original: Optional[str] = None
    candidate_original: Optional[str] = None
    tolerance_applied: Optional[float] = None
    note: Optional[str] = None


class ConflictingAttribute(BaseModel):
    """Confirmed attribute discrepancy between target and candidate parts."""

    attribute: str
    target_value: Any
    candidate_value: Any
    unit: Optional[str] = None
    severity: ConflictSeverity
    reason: str


class MissingAttribute(BaseModel):
    """Technical specification present on one side (or expected) and absent on the other."""

    attribute: str
    missing_on: Literal["TARGET", "CANDIDATE", "BOTH"]
    importance: Literal["CRITICAL", "IMPORTANT", "OPTIONAL"]
    present_value: Optional[Any] = None
    unit: Optional[str] = None


class AmbiguousSpecFinding(BaseModel):
    """Ambiguous or multi-valued attribute surfaced during comparison."""

    side: Literal["TARGET", "CANDIDATE"]
    raw_text: str
    candidate_attributes: List[str] = Field(default_factory=list)
    reason: str


class CompatibilityResult(BaseModel):
    """Explainable, machine-readable technical compatibility assessment."""

    classification: CompatibilityClassification
    confidence: CompatibilityConfidence
    requires_engineering_validation: bool
    same_canonical_identity: bool = False
    summary: str
    decision_reasons: List[str] = Field(default_factory=list)
    matching_attributes: List[MatchingAttribute] = Field(default_factory=list)
    conflicting_attributes: List[ConflictingAttribute] = Field(default_factory=list)
    missing_attributes: List[MissingAttribute] = Field(default_factory=list)
    ambiguous_attributes: List[AmbiguousSpecFinding] = Field(default_factory=list)
    informational_differences: List[str] = Field(default_factory=list)
    target_specs: ExtractedTechnicalSpecs
    candidate_specs: ExtractedTechnicalSpecs
