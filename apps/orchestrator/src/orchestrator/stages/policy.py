"""Stage 3: CandidatePool + GlobalPolicy -> ScoredCandidates.

Deterministic first (rules.py, then the domain validator through the validate_offering MCP
tool), then one structured LLM call ranks what survived. Validation:
- an offering is validated through its catalog DataResources (`raw["dataResources"]`, hydrated
  with get_service_offering when the Search stage only saw the compact search hit);
- at most MAX_RESOURCES_PER_OFFERING resources; the worst *applicable* verdict decides;
- UNAVAILABLE (tool error / unparseable), NO_SAMPLE (resource has no anonymized_extract) and
  NO_RESOURCES (offering lists none) are informational: `applicable=False`, never an exclusion;
- INVALID_SEMANTIC_MISMATCH is informational too (no registered profile matched the sample);
- `catalogue_entry` (soft rule) = validate_offering {offeringId} on the catalogue entry and its
  usage conditions (DS4Skills CAT-02/03/11); a failure lowers the ranking, never excludes;
- other applicable INVALID_* excludes; VALID_WITH_WARNING never excludes (the ranking model
  weighs it).
"""

from __future__ import annotations

import json
from typing import Any

from ..logging_config import get_logger
from ..models import (
    Candidate,
    CandidatePool,
    GlobalPolicy,
    PolicyRanking,
    RuleResult,
    ScoredCandidate,
    ScoredCandidates,
    StageRecord,
    ValidationSummary,
)
from ..rules import evaluate_rules, has_hard_violation
from . import LlmLike, McpLike, call_recorded

log = get_logger("orchestrator.stages.policy")

UNAVAILABLE = "UNAVAILABLE"
NO_RESOURCES = "NO_RESOURCES"
NOT_APPLICABLE = {UNAVAILABLE, "NO_SAMPLE", NO_RESOURCES}
# The Policy never passes a profile, so the validator auto-picks the best match; when NO
# registered profile fits, every profile yields INVALID_SEMANTIC_MISMATCH and the "best" is
# registry-order noise. Excluding on it would drop every offering from an unknown domain.
AUTO_PROFILE_INFORMATIONAL = {"INVALID_SEMANTIC_MISMATCH"}
MAX_RESOURCES_PER_OFFERING = 3
DEFAULT_SCORE = 0.5
# higher = worse; used to pick the decisive verdict among an offering's resources
STATUS_SEVERITY = {
    "VALID": 0, "VALID_WITH_WARNING": 1, "INVALID_MISSING_REQUIRED": 2,
    "INVALID_SEMANTIC_MISMATCH": 3, "INVALID_STRUCTURE": 4, "INVALID_UNKNOWN_PROFILE": 5,
}

POLICY_SYSTEM = """You are the Policy stage of a data-space mediation agent. Rank the given \
candidates for their layer under the global policy. Hard rule violations were already excluded; \
you see rule results (a failed soft rule such as PII is a real concern, weigh it), the domain \
validator verdict on the offering's data resources (VALID / VALID_WITH_WARNING = formally valid \
but the AI layer doubts the content, weigh it down / INVALID_* were excluded already / \
UNAVAILABLE, NO_SAMPLE, NO_RESOURCES = the validator could not judge the data — do not punish \
for it, "applicable: false" / INVALID_SEMANTIC_MISMATCH = no registered profile matched the \
sample (informational, do not punish)), and the candidate summary. The `catalogue_entry` soft \
rule = the catalogue entry's DS4Skills metadata/usage-condition compliance; a failed one is a \
real concern, weigh it down. Give every listed \
candidate a score from 0.0 to 1.0 with a one-sentence rationale in the language of the \
candidate summaries. \
Return exactly one item per candidate id given."""


def _resource_ids(raw: dict[str, Any]) -> list[str]:
    ids: list[str] = []
    for item in raw.get("dataResources") or []:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict) and isinstance(item.get("_id"), str):
            ids.append(item["_id"])
    return ids[:MAX_RESOURCES_PER_OFFERING]


async def _hydrate(candidate: Candidate, mcp: McpLike, record: StageRecord) -> bool:
    """Search's compact search_catalog hit has no dataResources: fetch the full offering once.
    True on success, False when the call errored or the body was not a JSON object."""
    text, is_error = await call_recorded("get_service_offering", {"id": candidate.id}, mcp, record)
    if is_error:
        return False
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    candidate.raw.update(data)
    return True


async def _catalogue_entry(candidate: Candidate, mcp: McpLike, record: StageRecord) -> RuleResult:
    """DS4Skills CAT-02/03/11 as a soft rule: the catalogue entry and its usage conditions are
    validated by the validator's document profiles; a failure lowers the ranking, never excludes."""
    text, is_error = await call_recorded("validate_offering", {"offeringId": candidate.id}, mcp,
                                         record)
    if is_error:
        return RuleResult(rule="catalogue_entry", passed=True, severity="soft",
                          detail="no data (validator unavailable)")
    try:
        data: Any = json.loads(text)
        status = data["overallStatus"]
        if not isinstance(status, str):
            raise TypeError(f"overallStatus is {type(status).__name__}")
        entry = data.get("entry") or {}
        summary = (entry.get("feedback") or {}).get("summary") or ""
        policies = [str(p.get("overallStatus")) for p in data.get("policies") or []]
    except (json.JSONDecodeError, AttributeError, TypeError, KeyError) as exc:
        record.tool_calls[-1].is_error = True
        return RuleResult(rule="catalogue_entry", passed=True, severity="soft",
                          detail=f"no data (unparseable: {exc})")
    passed = status in ("VALID", "VALID_WITH_WARNING")
    detail = f"{status}: {summary}; policies: {policies}" if policies else f"{status}: {summary}"
    return RuleResult(rule="catalogue_entry", passed=passed, severity="soft", detail=detail)


async def _validate_resource(resource_id: str, mcp: McpLike, record: StageRecord,
                             ) -> ValidationSummary:
    text, is_error = await call_recorded("validate_offering", {"resourceId": resource_id}, mcp,
                                         record)
    if is_error:
        return ValidationSummary(overall_status=UNAVAILABLE, feedback_summary=text,
                                 applicable=False, resource_ids=[resource_id])
    try:
        data: Any = json.loads(text)
        status = data["overallStatus"]
        if not isinstance(status, str):
            raise TypeError(f"overallStatus is {type(status).__name__}")
        feedback = data.get("feedback")
        summary = feedback.get("summary") if isinstance(feedback, dict) else None
        if not isinstance(summary, str):
            violations = data.get("shaclViolations") or []
            summary = f"{len(violations)} SHACL violations" if violations else "conforms"
    except (json.JSONDecodeError, AttributeError, TypeError, KeyError) as exc:
        record.tool_calls[-1].is_error = True
        return ValidationSummary(
            overall_status=UNAVAILABLE, applicable=False, resource_ids=[resource_id],
            feedback_summary=f"unparseable validator result: {exc}",
        )
    applicable = status not in NOT_APPLICABLE and status not in AUTO_PROFILE_INFORMATIONAL
    return ValidationSummary(overall_status=status, feedback_summary=summary,
                             applicable=applicable, resource_ids=[resource_id])


async def _validate(candidate: Candidate, mcp: McpLike, record: StageRecord,
                    hydrated: bool = True) -> ValidationSummary:
    ids = _resource_ids(candidate.raw)
    if not ids:
        if not hydrated and "dataResources" not in candidate.raw:
            return ValidationSummary(overall_status=UNAVAILABLE, applicable=False,
                                     feedback_summary="hydration failed: get_service_offering")
        return ValidationSummary(overall_status=NO_RESOURCES, applicable=False,
                                 feedback_summary="offering lists no data resources")
    parts = [await _validate_resource(rid, mcp, record) for rid in ids]
    applicable = [p for p in parts if p.applicable]
    decisive = (max(applicable, key=lambda p: STATUS_SEVERITY.get(p.overall_status, 99))
                if applicable else parts[0])
    return ValidationSummary(
        overall_status=decisive.overall_status, applicable=bool(applicable),
        resource_ids=[p.resource_ids[0] for p in parts],
        feedback_summary="; ".join(f"{p.resource_ids[0]}: {p.feedback_summary}" for p in parts),
    )


def _ranking_input(policy: GlobalPolicy, items: list[ScoredCandidate]) -> str:
    payload = {
        "policy": policy.model_dump(exclude_none=True),
        "candidates": [
            {
                "id": s.candidate.id, "layer": s.layer_role, "kind": s.candidate.kind,
                "name": s.candidate.name, "summary": s.candidate.summary,
                "rules": [r.model_dump() for r in s.rule_results],
                "validation": s.validation.model_dump() if s.validation else None,
            }
            for s in items
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


async def run_policy(
    pool: CandidatePool, policy: GlobalPolicy, llm: LlmLike, mcp: McpLike, record: StageRecord,
) -> ScoredCandidates:
    record.input_summary = "; ".join(f"{layer}: {len(c)}" for layer, c in pool.by_layer.items())
    items: list[ScoredCandidate] = []
    for layer_role, candidates in pool.by_layer.items():
        for candidate in candidates:
            is_source_offering = layer_role == "data_source" and candidate.kind == "offering"
            hydrated = True
            if is_source_offering and "dataResources" not in candidate.raw:
                hydrated = await _hydrate(candidate, mcp, record)
            results = evaluate_rules(candidate, policy)
            if is_source_offering:
                results.append(await _catalogue_entry(candidate, mcp, record))
            scored = ScoredCandidate(
                candidate=candidate, layer_role=layer_role, rule_results=results,
                score=DEFAULT_SCORE, rationale="not ranked by model"
            )
            if has_hard_violation(results):
                scored.excluded, scored.score = True, 0.0
                scored.rationale = "; ".join(
                    r.detail for r in results if not r.passed and r.severity == "hard"
                )
                items.append(scored)
                continue
            if is_source_offering:
                scored.validation = await _validate(candidate, mcp, record, hydrated)
                if (
                    scored.validation.applicable
                    and scored.validation.overall_status.startswith("INVALID_")
                ):
                    scored.excluded, scored.score = True, 0.0
                    scored.rationale = f"validator: {scored.validation.overall_status}"
            items.append(scored)

    ranked = [s for s in items if not s.excluded]
    if ranked:
        ranking = await llm.parse(
            "policy", system=POLICY_SYSTEM,
            messages=[{"role": "user", "content": _ranking_input(policy, ranked)}],
            output_format=PolicyRanking, calls=record.llm_calls
        )
        by_id = {r.candidate_id: r for r in ranking.items}
        for s in ranked:
            hit = by_id.get(s.candidate.id)
            if hit is None:
                log.warning("policy: model did not rank %s", s.candidate.id)
                continue
            s.score = min(1.0, max(0.0, hit.score))
            s.rationale = hit.rationale
    log.info("policy: %d candidates, %d excluded", len(items), sum(s.excluded for s in items))
    return ScoredCandidates(items=items)
