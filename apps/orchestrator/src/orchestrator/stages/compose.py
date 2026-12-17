"""Stage 4: ChainSchema + ScoredCandidates -> ChainProposal (one structured call, no tools).

The negotiation_plan names write tools. This stage never executes it: execute.py does, and when
the mandate requires human approval, only the steps that a human approved.

When the schema asks for a data source and none is eligible, the stage makes no model call and
returns an empty chain (the refusal point of a request no catalogue entry can serve)."""

from __future__ import annotations

import json

from ..logging_config import get_logger
from ..models import (
    Candidate,
    ChainProposal,
    ChainProposalDraft,
    ChainSchema,
    PlannedWrite,
    RejectedCandidate,
    ScoredCandidate,
    ScoredCandidates,
    StageRecord,
)
from . import LlmLike, StageError

log = get_logger("orchestrator.stages.compose")

TOP_PER_LAYER = 5
DATA_SOURCE_ROLE = "data_source"
NO_ELIGIBLE_SOURCE = "No eligible data source under the requested conditions."

COMPOSE_SYSTEM = """You are the Compose stage of a data-space mediation agent. Build the final \
service chain: pick exactly one candidate per layer of the schema when a suitable, non-excluded \
candidate exists (skip a layer only if none fits, and say so in the justification). Use \
candidate ids exactly as given; never use an excluded id. Write a justification a data-space \
participant can act on. Propose a negotiation_plan using only these tools: register_offering \
(arguments: name, description, basedOnOfferingId = the chosen data_source candidate id), \
patch_quality_score (arguments: resourceId, score), \
start_negotiation (arguments: offeringId, consumerId, consumerOfferingId, purpose) — string \
values only. \
patch_quality_score.resourceId must be a DataResource _id taken from the chosen offering's \
dataResources list (data_resource_ids in the candidate), never the offering id. \
start_negotiation.consumerId must be the consumer PARTICIPANT id (the consumer offering's \
providedBy, provided_by in the candidate); offeringId is the provider offering id; \
consumerOfferingId is the chosen consumer candidate id. List \
rejected candidates with a short reason. Write why/justification/reason in the language of the \
candidate summaries."""


def _data_resource_ids(cand: Candidate) -> list[str]:
    ids: list[str] = []
    for r in cand.raw.get("dataResources") or []:
        rid = r.get("_id") if isinstance(r, dict) else r
        if isinstance(rid, str) and rid:
            ids.append(rid)
    return ids[:3]


def _provided_by(cand: Candidate) -> str | None:
    pb = cand.raw.get("providedBy")
    if isinstance(pb, dict):
        pb = pb.get("_id")
    return pb if isinstance(pb, str) and pb else None


def _compose_input(schema: ChainSchema, scored: ScoredCandidates) -> str:
    by_layer: dict[str, list[ScoredCandidate]] = {}
    for item in scored.items:
        if not item.excluded:
            by_layer.setdefault(item.layer_role, []).append(item)
    payload = {
        "schema": schema.model_dump(exclude_none=True),
        "candidates_by_layer": {
            layer: [
                {"id": s.candidate.id, "name": s.candidate.name, "kind": s.candidate.kind,
                 "summary": s.candidate.summary, "score": s.score, "rationale": s.rationale,
                 "validation": s.validation.overall_status if s.validation else None,
                 "data_resource_ids": _data_resource_ids(s.candidate),
                 "provided_by": _provided_by(s.candidate)}
                for s in sorted(items, key=lambda s: s.score, reverse=True)[:TOP_PER_LAYER]
            ]
            for layer, items in by_layer.items()
        },
        "excluded": [
            {"id": s.candidate.id, "name": s.candidate.name, "layer": s.layer_role,
             "reason": s.rationale}
            for s in scored.items if s.excluded
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


def _rejected(scored: ScoredCandidates, listed: set[str]) -> list[RejectedCandidate]:
    """The excluded candidates not already listed, each with its policy rationale."""
    return [
        RejectedCandidate(candidate_id=s.candidate.id, name=s.candidate.name, reason=s.rationale)
        for s in scored.items if s.excluded and s.candidate.id not in listed
    ]


def has_no_eligible_source(schema: ChainSchema, scored: ScoredCandidates) -> bool:
    """The schema asks for a data source layer and no non-excluded candidate was found for it."""
    wanted = any(layer.role == DATA_SOURCE_ROLE for layer in schema.layers)
    return wanted and not any(s.layer_role == DATA_SOURCE_ROLE and not s.excluded
                              for s in scored.items)


async def run_compose(
    schema: ChainSchema, scored: ScoredCandidates, llm: LlmLike, record: StageRecord,
) -> ChainProposal:
    allowed = {s.candidate.id for s in scored.items if not s.excluded}
    record.input_summary = f"{len(allowed)} eligible / {len(scored.items)} candidates"
    if has_no_eligible_source(schema, scored):
        record.input_summary += ": short-circuited, no eligible data_source candidate"
        rejected = _rejected(scored, set())
        log.info("compose: short-circuited, no eligible data source (%d rejected)", len(rejected))
        return ChainProposal(chain=[], justification=NO_ELIGIBLE_SOURCE, negotiation_plan=[],
                             rejected=rejected)
    draft = await llm.parse("compose", system=COMPOSE_SYSTEM,
                            messages=[{"role": "user", "content": _compose_input(schema,
                                                                                   scored)}],
                            output_format=ChainProposalDraft, calls=record.llm_calls)
    if not draft.chain:
        raise StageError("compose produced an empty chain")
    for link in draft.chain:
        if link.candidate_id not in allowed:
            msg = f"compose referenced unknown or excluded candidate {link.candidate_id}"
            raise StageError(msg)

    listed = {r.candidate_id for r in draft.rejected}
    rejected = list(draft.rejected) + _rejected(scored, listed)
    plan = [PlannedWrite(tool=w.tool, arguments={a.key: a.value for a in w.arguments})
            for w in draft.negotiation_plan]
    log.info("compose: %d links, %d planned writes, %d rejected", len(draft.chain),
             len(plan), len(rejected))
    return ChainProposal(chain=draft.chain, justification=draft.justification,
                         negotiation_plan=plan, rejected=rejected)
