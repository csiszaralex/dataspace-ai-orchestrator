import json

import pytest

from orchestrator.models import (
    Candidate,
    ChainLink,
    ChainProposalDraft,
    ChainSchema,
    LayerRequirement,
    PlannedArgument,
    PlannedWriteDraft,
    RejectedCandidate,
    ScoredCandidate,
    ScoredCandidates,
    StageRecord,
)
from orchestrator.stages import StageError
from orchestrator.stages.compose import COMPOSE_SYSTEM, NO_ELIGIBLE_SOURCE, run_compose
from tests.fakes import FakeLlm


def _scored(id: str, layer: str, score: float, excluded: bool = False) -> ScoredCandidate:
    cand = Candidate(id=id, kind="offering", name=id.upper(), summary="s", source_tool="t")
    return ScoredCandidate(candidate=cand, layer_role=layer, score=score, excluded=excluded,
                           rationale="bad region" if excluded else "ok")


def _inputs() -> tuple[ChainSchema, ScoredCandidates]:
    schema = ChainSchema(layers=[LayerRequirement(role="data_source", description="d"),
                                 LayerRequirement(role="consumer", description="c")])
    scored = ScoredCandidates(items=[
        _scored("fr", "data_source", 0.9), _scored("us", "data_source", 0.0, excluded=True),
        _scored("uni", "consumer", 0.7),
    ])
    return schema, scored


def _record() -> StageRecord:
    return StageRecord(name="compose", started_at="2026-09-30T10:00:00Z")


async def test_compose_builds_proposal_and_appends_missing_rejections() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(ChainProposalDraft(
        chain=[ChainLink(layer_role="data_source", candidate_id="fr", name="FR", why="best"),
               ChainLink(layer_role="consumer", candidate_id="uni", name="UNI", why="fits")],
        justification="because",
        negotiation_plan=[
            PlannedWriteDraft(
                tool="start_negotiation",
                arguments=[PlannedArgument(key="offeringId", value="fr")]
            )
        ],
        rejected=[],
    ))
    schema, scored = _inputs()
    record = _record()
    proposal = await run_compose(schema, scored, llm, record)
    assert [link.candidate_id for link in proposal.chain] == ["fr", "uni"]
    assert proposal.negotiation_plan[0].tool == "start_negotiation"
    assert proposal.negotiation_plan[0].arguments == {"offeringId": "fr"}
    expected_rejected = [
        RejectedCandidate(candidate_id="us", name="US", reason="bad region")
    ]
    assert proposal.rejected == expected_rejected
    sent = llm.parse_calls[0]["messages"][0]["content"]
    assert '"fr"' in sent and '"us"' in sent and "excluded" in sent
    assert '"data_resource_ids"' in sent and '"provided_by"' in sent
    assert len(record.llm_calls) == 1


async def test_compose_rejects_unknown_or_excluded_candidate() -> None:
    schema, scored = _inputs()
    for bad in ("ghost", "us"):
        llm = FakeLlm()
        llm.parse_queue.append(ChainProposalDraft(
            chain=[ChainLink(layer_role="data_source", candidate_id=bad, name="?", why="?")],
            justification="j", negotiation_plan=[], rejected=[]))
        with pytest.raises(StageError, match=bad):
            await run_compose(schema, scored, llm, _record())


async def test_compose_rejects_empty_chain() -> None:
    schema, scored = _inputs()
    llm = FakeLlm()
    llm.parse_queue.append(ChainProposalDraft(
        chain=[], justification="none", negotiation_plan=[], rejected=[]
    ))
    with pytest.raises(StageError, match="empty chain"):
        await run_compose(schema, scored, llm, _record())


async def test_compose_short_circuits_without_an_eligible_data_source() -> None:
    schema, _ = _inputs()
    scored = ScoredCandidates(items=[
        _scored("us", "data_source", 0.0, excluded=True), _scored("uni", "consumer", 0.7),
    ])
    llm = FakeLlm()
    record = _record()
    proposal = await run_compose(schema, scored, llm, record)
    assert llm.parse_calls == [] and record.llm_calls == []
    assert proposal.chain == [] and proposal.negotiation_plan == []
    assert proposal.justification == NO_ELIGIBLE_SOURCE
    assert proposal.rejected == [RejectedCandidate(candidate_id="us", name="US",
                                                   reason="bad region")]
    assert "short-circuited" in record.input_summary


async def test_compose_short_circuits_when_the_layer_has_no_candidate_at_all() -> None:
    schema, _ = _inputs()
    scored = ScoredCandidates(items=[_scored("uni", "consumer", 0.7)])
    llm = FakeLlm()
    proposal = await run_compose(schema, scored, llm, _record())
    assert llm.parse_calls == [] and proposal.chain == [] and proposal.rejected == []


async def test_compose_still_asks_the_model_when_only_another_layer_is_empty() -> None:
    schema, _ = _inputs()
    scored = ScoredCandidates(items=[
        _scored("fr", "data_source", 0.9), _scored("uni", "consumer", 0.0, excluded=True),
    ])
    llm = FakeLlm()
    llm.parse_queue.append(ChainProposalDraft(
        chain=[ChainLink(layer_role="data_source", candidate_id="fr", name="FR", why="w")],
        justification="j", negotiation_plan=[], rejected=[]))
    proposal = await run_compose(schema, scored, llm, _record())
    assert len(llm.parse_calls) == 1 and [x.candidate_id for x in proposal.chain] == ["fr"]


async def test_compose_without_a_data_source_layer_in_the_schema_is_unchanged() -> None:
    schema = ChainSchema(layers=[LayerRequirement(role="consumer", description="c")])
    scored = ScoredCandidates(items=[_scored("uni", "consumer", 0.7)])
    llm = FakeLlm()
    llm.parse_queue.append(ChainProposalDraft(
        chain=[ChainLink(layer_role="consumer", candidate_id="uni", name="UNI", why="w")],
        justification="j", negotiation_plan=[], rejected=[]))
    proposal = await run_compose(schema, scored, llm, _record())
    assert len(llm.parse_calls) == 1 and len(proposal.chain) == 1


def test_compose_system_prompt_pins_write_argument_ids() -> None:
    assert "dataResources" in COMPOSE_SYSTEM and "providedBy" in COMPOSE_SYSTEM
    assert "patch_quality_score.resourceId" in COMPOSE_SYSTEM
    assert "basedOnOfferingId" in COMPOSE_SYSTEM
    assert "start_negotiation.consumerId" in COMPOSE_SYSTEM


async def test_compose_input_carries_resource_and_provider_ids() -> None:
    schema, scored = _inputs()
    scored.items[0].candidate.raw = {
        "dataResources": [{"_id": "r1"}, "r2", {"_id": "r3"}, {"_id": "r4"}],
        "providedBy": {"_id": "p1", "name": "X"},
    }
    scored.items[2].candidate.raw = {"providedBy": "p2"}
    llm = FakeLlm()
    llm.parse_queue.append(ChainProposalDraft(
        chain=[ChainLink(layer_role="data_source", candidate_id="fr", name="FR", why="w")],
        justification="j", negotiation_plan=[], rejected=[]))
    await run_compose(schema, scored, llm, _record())
    payload = json.loads(llm.parse_calls[0]["messages"][0]["content"])
    fr = payload["candidates_by_layer"]["data_source"][0]
    assert fr["data_resource_ids"] == ["r1", "r2", "r3"] and fr["provided_by"] == "p1"
    uni = payload["candidates_by_layer"]["consumer"][0]
    assert uni["data_resource_ids"] == [] and uni["provided_by"] == "p2"


def test_prompt_names_the_consumer_offering_argument() -> None:
    assert "start_negotiation (arguments: offeringId, consumerId, consumerOfferingId, purpose)" \
        in COMPOSE_SYSTEM
    assert "consumerOfferingId is the chosen consumer candidate id" in COMPOSE_SYSTEM
