"""Katalógus-bejegyzés és usage-feltételek ellenőrzése (DS4Skills CAT-02/03/11), valamint a
validátor saját minőség-deklarációja (CAT-05/06/07) — a dokumentum-profilok hívói."""

from __future__ import annotations

from typing import Any

from .aggregator import Aggregator
from .feedback import build_feedback
from .layers.structural import strip_jsonld
from .models import OfferingValidationResult, OverallStatus, QualityDeclaration, ValidationResult

ENTRY_PROFILE = "ds4s:CatalogueEntry"
POLICY_PROFILE = "ds4s:UsageConditions"
# higher = worse (same order as the orchestrator's Policy stage)
_SEVERITY = {
    OverallStatus.VALID: 0, OverallStatus.VALID_WITH_WARNING: 1,
    OverallStatus.INVALID_MISSING_REQUIRED: 2, OverallStatus.INVALID_SEMANTIC_MISMATCH: 3,
    OverallStatus.INVALID_STRUCTURE: 4, OverallStatus.INVALID_UNKNOWN_PROFILE: 5,
    OverallStatus.NO_SAMPLE: 6,
}


async def validate_offering_document(
    aggregator: Aggregator, offering: dict[str, Any], offering_id: str,
) -> OfferingValidationResult:
    entry = await aggregator.validate(strip_jsonld(offering), ENTRY_PROFILE, offering_id)
    raw = offering.get("policy")
    items: list[Any] = raw if isinstance(raw, list) else ([] if raw is None else [raw])
    policies: list[ValidationResult] = []
    for i, policy in enumerate(items):
        rid = f"{offering_id}#policy-{i}"
        if isinstance(policy, dict):
            policies.append(await aggregator.validate(strip_jsonld(policy), POLICY_PROFILE, rid))
        else:
            # never skip a policy silently: a non-object entry is a structural failure
            policies.append(ValidationResult(
                resource_id=rid, domain_profile=POLICY_PROFILE, structurally_valid=False,
                shacl_conforms=False, shacl_violations=[], ai_assessment=None,
                overall_status=OverallStatus.INVALID_STRUCTURE,
                feedback=build_feedback(POLICY_PROFILE, OverallStatus.INVALID_STRUCTURE, []),
            ))
    worst = max([entry, *policies], key=lambda r: _SEVERITY.get(r.overall_status, 9))
    return OfferingValidationResult(offering_id=offering_id, entry=entry, policies=policies,
                                    overall_status=worst.overall_status)


def build_quality_declaration(result: ValidationResult, validated_at: str, *, score: float,
                              ) -> QualityDeclaration:
    """A visszaírt deklaráció mindig megnevez legalább egy korlátot: egyetlen mintarekordon
    alapul (CAT-06), tanácsadó jellegű (CAT-07), és jelzi az AI-réteg kételyét, ha volt."""
    limitations = ["Egyetlen anonimizált mintarekord (anonymized_extract) alapján"]
    if result.shacl_violations:
        limitations.append(f"{len(result.shacl_violations)} SHACL-eredmény a(z) "
                           f"{result.domain_profile} profil szerint")
    ai = result.ai_assessment
    if ai is not None and not ai.is_semantic_match:
        limitations.append(f"Az AI-réteg tartalmi eltérést jelzett: {ai.rationale}")
    return QualityDeclaration(
        score=score, status=result.overall_status, profile=result.domain_profile,
        validated_at=validated_at, method="structural+shacl" + ("+ai" if ai is not None else ""),
        sample_size=1, limitations=limitations, advisory=True,
        confidence=ai.confidence if ai is not None else None,
    )
