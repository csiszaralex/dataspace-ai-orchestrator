"""Combines the three validation layers into a single ValidationResult."""

from typing import Any

from .feedback import build_feedback
from .layers.shacl_validation import run_shacl
from .layers.structural import StructuralError, to_rdf_graph
from .models import OverallStatus, ShaclViolation, ValidationResult
from .ontology_loader import OntologyLoader

# Threshold above which "many missing required fields" is treated as a semantic
# mismatch (the payload is probably not of this domain at all) rather than just
# a missing-field issue.
_SEMANTIC_MISMATCH_THRESHOLD = 3


class Aggregator:
    def __init__(self, loader: OntologyLoader, ai_enabled: bool = False) -> None:
        self._loader = loader
        self._ai_enabled = ai_enabled

    def validate(
        self,
        data_resource: dict[str, Any],
        profile: str,
        resource_id: str | None,
    ) -> ValidationResult:
        # Layer 1: structural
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

        # Layer 3: AI (off in Phase 1 by default)
        ai_assessment = None  # populated later

        status = _classify(conforms, violations)
        return ValidationResult(
            resource_id=resource_id,
            domain_profile=profile,
            structurally_valid=True,
            shacl_conforms=conforms,
            shacl_violations=violations,
            ai_assessment=ai_assessment,
            overall_status=status,
            feedback=build_feedback(profile, status, violations),
        )


def _classify(conforms: bool, violations: list[ShaclViolation]) -> OverallStatus:
    if conforms:
        return OverallStatus.VALID
    if len(violations) >= _SEMANTIC_MISMATCH_THRESHOLD:
        return OverallStatus.INVALID_SEMANTIC_MISMATCH
    return OverallStatus.INVALID_MISSING_REQUIRED


def _classify_structural_failure(profile: str, loader: OntologyLoader) -> OverallStatus:
    if profile not in loader.profiles():
        return OverallStatus.INVALID_UNKNOWN_PROFILE
    return OverallStatus.INVALID_STRUCTURE
