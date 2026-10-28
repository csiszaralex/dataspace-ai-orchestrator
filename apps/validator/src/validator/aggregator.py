"""Combines the three validation layers into a single ValidationResult."""

from typing import Any

from .feedback import build_feedback
from .layers.ai_assessment import AiLike
from .layers.shacl_validation import run_shacl
from .layers.structural import StructuralError, strip_jsonld, to_rdf_graph
from .models import AiAssessment, OverallStatus, ShaclViolation, ValidationResult
from .ontology_loader import OntologyLoader

# >= 3 distinct required paths missing -> probably not of this domain at all
# (semantic mismatch), rather than just a missing-field / bad-value issue.
_SEMANTIC_MISMATCH_THRESHOLD = 3
WARNING_CONFIDENCE = 0.8  # VALID + (no semantic match, confidence >= 0.8) -> warning


class Aggregator:
    """Runs the layers. Document profiles (kind ``document``) ignore any provider
    ``@context``/``@id``/``@type`` (stripped before lifting); record profiles honour a dict
    ``@context`` and replace a non-dict one (see ``layers.structural``)."""

    def __init__(self, loader: OntologyLoader, ai: AiLike | None = None) -> None:
        self._loader = loader
        self._ai = ai

    async def validate(
        self,
        data_resource: dict[str, Any],
        profile: str,
        resource_id: str | None,
    ) -> ValidationResult:
        # Layer 1: structural
        try:
            if self._loader.entry(profile).kind == "document":
                data_resource = strip_jsonld(data_resource)
        except KeyError:
            pass   # unknown profile: to_rdf_graph reports it as a structural failure
        try:
            graph, _ = to_rdf_graph(data_resource, profile=profile, loader=self._loader)
        except StructuralError:
            status = _classify_structural_failure(profile, self._loader)
            return ValidationResult(
                resource_id=resource_id,
                domain_profile=profile,
                structurally_valid=False,
                shacl_conforms=False,
                shacl_violations=[],
                ai_assessment=None,
                overall_status=status,
                feedback=build_feedback(profile, status, []),
            )

        # Layer 2: SHACL
        conforms, raw_violations = run_shacl(graph, profile=profile, loader=self._loader)
        violations = [ShaclViolation(**v) for v in raw_violations]

        try:
            kind = self._loader.entry(profile).kind
        except KeyError:
            kind = "record"
        status = _classify(conforms, violations, kind)

        # Layer 3: AI (optional; never overrides the SHACL verdict, only VALID -> warning)
        ai_assessment: AiAssessment | None = None
        ai_error: str | None = None
        if self._ai is not None:
            ai_assessment, ai_error = await self._ai.assess(
                data_resource, profile, self._loader.comment_for(profile), violations
            )
            if (
                status == OverallStatus.VALID
                and ai_assessment is not None
                and not ai_assessment.is_semantic_match
                and ai_assessment.confidence >= WARNING_CONFIDENCE
            ):
                status = OverallStatus.VALID_WITH_WARNING

        suggestions = ai_assessment.suggestions if ai_assessment is not None else []
        return ValidationResult(
            resource_id=resource_id,
            domain_profile=profile,
            structurally_valid=True,
            shacl_conforms=conforms,
            shacl_violations=violations,
            ai_assessment=ai_assessment,
            ai_error=ai_error,
            overall_status=status,
            feedback=build_feedback(profile, status, violations, suggestions),
        )


def _classify(
    conforms: bool, violations: list[ShaclViolation], kind: str = "record"
) -> OverallStatus:
    if conforms:
        return OverallStatus.VALID
    if kind == "document":  # the foreign-domain heuristic only makes sense for record best-match
        return OverallStatus.INVALID_MISSING_REQUIRED
    missing_paths = {v.path for v in violations
                     if v.constraint == "MinCountConstraintComponent" and v.severity == "Violation"}
    if len(missing_paths) >= _SEMANTIC_MISMATCH_THRESHOLD:
        return OverallStatus.INVALID_SEMANTIC_MISMATCH
    return OverallStatus.INVALID_MISSING_REQUIRED


def _classify_structural_failure(profile: str, loader: OntologyLoader) -> OverallStatus:
    if profile not in loader.profiles():
        return OverallStatus.INVALID_UNKNOWN_PROFILE
    return OverallStatus.INVALID_STRUCTURE
