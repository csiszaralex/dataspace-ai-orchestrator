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
from orchestrator.stages.compose import run_compose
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
