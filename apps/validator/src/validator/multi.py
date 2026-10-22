"""Multi-profile validation: run every requested profile, rank, pick best match.

Rank: status order (VALID > VALID_WITH_WARNING > INVALID_MISSING_REQUIRED >
INVALID_SEMANTIC_MISMATCH > others) -> fewer SHACL violations -> higher AI confidence in a
positive match. `mode="all"` reports the WORST status as overall (AND semantics).
"""

from __future__ import annotations

from typing import Any, Literal

from .aggregator import Aggregator
from .models import MultiValidationResult, OverallStatus, ValidationResult
from .ontology_loader import OntologyLoader

STATUS_RANK: dict[OverallStatus, int] = {
    OverallStatus.VALID: 0,
    OverallStatus.VALID_WITH_WARNING: 1,
    OverallStatus.INVALID_MISSING_REQUIRED: 2,
    OverallStatus.INVALID_SEMANTIC_MISMATCH: 3,
    OverallStatus.INVALID_STRUCTURE: 4,
    OverallStatus.INVALID_UNKNOWN_PROFILE: 5,
    OverallStatus.NO_SAMPLE: 6,
}


def rank_key(result: ValidationResult) -> tuple[int, int, float]:
    ai = result.ai_assessment
    positive_confidence = ai.confidence if ai is not None and ai.is_semantic_match else 0.0
    return (STATUS_RANK[result.overall_status], len(result.shacl_violations), -positive_confidence)


async def validate_multi(
    aggregator: Aggregator,
    loader: OntologyLoader,
    data_resource: dict[str, Any],
    profiles: list[str] | Literal["all"],
    mode: Literal["best-match", "all"],
    resource_id: str | None,
) -> MultiValidationResult:
    """Validate against several profiles.

    ``profiles="all"`` means every *record* profile (``kind == "record"``); document profiles
    (``ds4s:*``) run only when named explicitly in the list.
    """
    # "all" means every *record* profile; document profiles (ds4s:*) are opt-in by name
    names = loader.profiles(kind="record") if profiles == "all" else list(profiles)
    results = [await aggregator.validate(data_resource, p, resource_id) for p in names]
    if not results:
        raise ValueError("validate_multi: no profiles to validate")
    results.sort(key=rank_key)
    best = results[0]
    overall = (max(results, key=rank_key) if mode == "all" else best).overall_status
    return MultiValidationResult(results=results, best_match=best, mode=mode,
                                 overall_status=overall)
