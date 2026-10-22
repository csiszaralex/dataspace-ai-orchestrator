"""Pydantic schemas for the validator REST API and internal use."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def _to_camel(s: str) -> str:
    parts = s.split("_")
    return parts[0] + "".join(p.title() for p in parts[1:])


class _Base(BaseModel):
    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
    )


class OverallStatus(StrEnum):
    VALID = "VALID"
    VALID_WITH_WARNING = "VALID_WITH_WARNING"
    INVALID_MISSING_REQUIRED = "INVALID_MISSING_REQUIRED"
    INVALID_SEMANTIC_MISMATCH = "INVALID_SEMANTIC_MISMATCH"
    INVALID_UNKNOWN_PROFILE = "INVALID_UNKNOWN_PROFILE"
    INVALID_STRUCTURE = "INVALID_STRUCTURE"
    NO_SAMPLE = "NO_SAMPLE"


class ValidationRequest(_Base):
    data_resource: dict[str, Any]
    domain_profile: str = Field(..., description="Ontology class IRI, pl. edu:CourseGradeRecord")
    resource_id: str | None = None


class ShaclViolation(_Base):
    path: str
    message: str
    severity: str
    value: str | None = None
    constraint: str | None = None


class AiAssessment(_Base):
    is_semantic_match: bool
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str
    suggestions: list[str] = Field(default_factory=list)


class FeedbackItem(_Base):
    path: str
    problem: str
    how_to_fix: str


class ProviderFeedback(_Base):
    summary: str
    items: list[FeedbackItem] = Field(default_factory=list)
    ai_suggestions: list[str] = Field(default_factory=list)


class ValidationResult(_Base):
    resource_id: str | None
    domain_profile: str
    structurally_valid: bool
    shacl_conforms: bool
    shacl_violations: list[ShaclViolation] = Field(default_factory=list)
    ai_assessment: AiAssessment | None = None
    overall_status: OverallStatus
    feedback: ProviderFeedback | None = None
    payload_source: Literal["inline", "anonymized_extract", "none"] = "inline"
    ai_error: str | None = None
    quality_score: float | None = None
    catalog_updated: bool = False


class MultiValidationRequest(_Base):
    data_resource: dict[str, Any]
    profiles: list[str] | Literal["all"] = "all"
    mode: Literal["best-match", "all"] = "best-match"
    resource_id: str | None = None


class MultiValidationResult(_Base):
    results: list[ValidationResult]
    best_match: ValidationResult | None
    mode: Literal["best-match", "all"]
    overall_status: OverallStatus


class OfferingValidationResult(_Base):
    offering_id: str
    entry: ValidationResult
    policies: list[ValidationResult] = Field(default_factory=list)
    overall_status: OverallStatus


class QualityDeclaration(_Base):
    """ds4s:QualityDeclaration — a validátor által kiállított minőség-deklaráció (CAT-05/06/07)."""

    score: float = Field(..., ge=0.0, le=1.0)
    status: OverallStatus
    profile: str
    validated_at: str
    validator: str = "thesis-validator/0.1"
    method: str
    sample_size: int = Field(..., ge=1)
    limitations: list[str]
    advisory: bool = True
    confidence: float | None = None
