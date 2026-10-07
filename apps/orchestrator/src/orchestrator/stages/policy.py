"""Stage 3: CandidatePool + GlobalPolicy -> ScoredCandidates.

Deterministic first (rules.py, validator via the validate_offering MCP tool), then one
structured LLM call ranks what survived. Contract notes:
- note 2: validator unreachable -> overall_status UNAVAILABLE, never an exclusion;
- note 3: for now the tool validates the ServiceOffering document itself (proxy), so the
  verdict is recorded but `applicable=False`; PROXY_VALIDATION flips when the tool
  validates the real DataResource via /validate/{id}.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..logging_config import get_logger, truncate
from ..mcp_client import ToolError
from ..models import (
    Candidate,
    CandidatePool,
    GlobalPolicy,
    PolicyRanking,
    ScoredCandidate,
    ScoredCandidates,
    StageRecord,
    ToolCall,
    ValidationSummary,
)
from ..rules import evaluate_rules, has_hard_violation
from . import LlmLike, McpLike

log = get_logger("orchestrator.stages.policy")

PROXY_VALIDATION = True   # set to False later (validate_offering -> resourceId + /validate/{id})
UNAVAILABLE = "UNAVAILABLE"
DEFAULT_SCORE = 0.5

POLICY_SYSTEM = """You are the Policy stage of a data-space mediation agent. Rank the given \
candidates for their layer under the global policy. Hard rule violations were already excluded; \
you see rule results (a failed soft rule such as PII is a real concern, weigh it), the domain \
validator status (VALID / VALID_WITH_WARNING / INVALID_* / UNAVAILABLE; UNAVAILABLE means the \
validator could not run — do not punish for it; when marked "applicable: false" the verdict is \
about the offering document, not the data, treat it as informational), and the candidate summary. \
Give every listed candidate a score from 0.0 to 1.0 with a one-sentence rationale in the \
language of the candidate summaries. Return exactly one item per candidate id given."""


async def _validate(candidate: Candidate, mcp: McpLike, record: StageRecord) -> ValidationSummary:
    arguments = {"offeringId": candidate.id}
    started = time.monotonic()
    is_error = False
    try:
        text = await mcp.call_tool("validate_offering", arguments)
        data: Any = json.loads(text)
        status = str(data.get("overallStatus", UNAVAILABLE))
        violations = data.get("shaclViolations") or []
        feedback = f"{len(violations)} SHACL violations" if violations else "conforms"
        summary = ValidationSummary(overall_status=status, feedback_summary=feedback,
                                    applicable=not PROXY_VALIDATION)
    except ToolError as exc:
        is_error, text = True, f"[error] {exc}"
        summary = ValidationSummary(
            overall_status=UNAVAILABLE, feedback_summary=str(exc), applicable=False
        )
    except (json.JSONDecodeError, AttributeError) as exc:
        is_error, text = True, f"[error] unparseable validator result: {exc}"
        summary = ValidationSummary(
            overall_status=UNAVAILABLE, feedback_summary=text, applicable=False
        )
    record.tool_calls.append(ToolCall(
        name="validate_offering", arguments=arguments, result_preview=truncate(text, 300),
        duration_ms=int((time.monotonic() - started) * 1000), is_error=is_error,
    ))
    return summary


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
            results = evaluate_rules(candidate, policy)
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
            if layer_role == "data_source" and candidate.kind == "offering":
                scored.validation = await _validate(candidate, mcp, record)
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
