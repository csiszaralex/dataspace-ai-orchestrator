"""Multi-profile validation: run every requested profile, rank, pick best match.

Rank: status order (VALID > VALID_WITH_WARNING > INVALID_MISSING_REQUIRED >
INVALID_SEMANTIC_MISMATCH > others) -> fewer distinct violated paths (results of severity
Violation; several results on one path count once, a node-level result without a path counts per
constraint component, warnings do not count) -> higher AI confidence in a positive match ->
fewer payload keys left unmapped by the profile's JSON-LD context -> registry order.
`mode="all"` reports the WORST status as overall (AND semantics).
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


def rank_key(result: ValidationResult, unmapped_keys: int = 0) -> tuple[int, int, float, int]:
    """Sort key, smaller is better; ``unmapped_keys`` comes from ``OntologyLoader.unmapped_keys``.

    The second component counts distinct violated paths, not SHACL results: one bad value can
    trip several constraints (datatype, range) on one path and must not outweigh missing keys.
    Only results of severity ``Violation`` count. A result without a path (``path == ""``, a
    node-level constraint) counts once per distinct constraint component.

    Ties left after this key keep the registry order (``list.sort`` is stable).
    """
    ai = result.ai_assessment
    positive_confidence = ai.confidence if ai is not None and ai.is_semantic_match else 0.0
    violated = {(v.path, "" if v.path else v.constraint)
                for v in result.shacl_violations if v.severity == "Violation"}
    violations = len(violated)
    return (STATUS_RANK[result.overall_status], violations, -positive_confidence, unmapped_keys)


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
    unmapped = {p: len(loader.unmapped_keys(p, data_resource)) for p in names}

    def key(result: ValidationResult) -> tuple[int, int, float, int]:
        return rank_key(result, unmapped[result.domain_profile])

    results.sort(key=key)
    best = results[0]
    overall = (max(results, key=key) if mode == "all" else best).overall_status
    return MultiValidationResult(results=results, best_match=best, mode=mode,
                                 overall_status=overall)
