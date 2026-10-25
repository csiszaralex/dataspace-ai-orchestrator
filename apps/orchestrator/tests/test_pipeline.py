import json

import pytest

from orchestrator.llm import LlmRefusal
from orchestrator.models import (
    CandidateDraft,
    ChainLink,
    ChainProposal,
    ChainProposalDraft,
    ChainSchema,
    GlobalPolicy,
    LayerCandidates,
    LayerRequirement,
    PolicyRanking,
    RankedItem,
    RejectedCandidate,
)
from orchestrator.pipeline import PipelineError, render_reply, run_pipeline
from tests.fakes import FakeLlm, FakeMcp, fake_message, text_block, tool_use_block

TOOLS = [
    {"name": "search_catalog", "description": "", "input_schema": {"type": "object"}},
    {"name": "validate_offering", "description": "", "input_schema": {"type": "object"}},
    {"name": "get_service_offering", "description": "", "input_schema": {"type": "object"}},
]
SEARCH_RESULT = json.dumps({
    "offers": {"items": [{"_id": "off1", "name": "Grades FR", "location": "FR"}]},
    "organizations": None, "projects": None, "infrastructureServices": None,
})


def _happy_llm() -> FakeLlm:
    llm = FakeLlm()
    llm.parse_queue += [
        ChainSchema(layers=[LayerRequirement(role="data_source", description="grades")],
                    policy=GlobalPolicy(region="EU")),
        LayerCandidates(candidates=[CandidateDraft(id="off1", name="Grades FR", summary="fits")]),
        PolicyRanking(items=[RankedItem(candidate_id="off1", score=0.8, rationale="good")]),
        ChainProposalDraft(
            chain=[ChainLink(layer_role="data_source", candidate_id="off1",
                             name="Grades FR", why="w")],
            justification="j", negotiation_plan=[], rejected=[],
        ),
    ]
    llm.create_queue += [
        fake_message(tool_use_block("search_catalog", {"search": "grades"}),
                     stop_reason="tool_use"),
        fake_message(text_block("found"), stop_reason="end_turn"),
    ]
    return llm


def _mcp() -> FakeMcp:
    return FakeMcp(TOOLS, {
        "search_catalog": lambda a: SEARCH_RESULT,
        "get_service_offering": lambda a: json.dumps(
            {"_id": "off1", "name": "Grades FR", "location": "FR",
             "dataResources": [{"_id": "dr1", "containsPII": False}]}
        ),
        "validate_offering": lambda a: json.dumps(
            {"overallStatus": "VALID", "shaclViolations": []} if "resourceId" in a
            else {"offeringId": a["offeringId"], "overallStatus": "VALID",
                  "entry": {"overallStatus": "VALID", "feedback": {"summary": "ok"}},
                  "policies": []}
        ),
    })


async def test_pipeline_happy_path_produces_proposal_and_four_ok_stages() -> None:
    resp = await run_pipeline("EU grades", llm=_happy_llm(), mcp=_mcp())
    assert resp.mode == "4stage" and resp.executed is False
    assert resp.proposal is not None and resp.proposal.chain[0].candidate_id == "off1"
    assert [s.name for s in resp.trace.stages] == ["decompose", "search", "policy", "compose"]
    assert all(s.status == "ok" for s in resp.trace.stages)
    assert resp.trace.stages[1].output is not None and "by_layer" in resp.trace.stages[1].output
    assert [t.name for t in resp.trace.stages[2].tool_calls] == [
        "get_service_offering", "validate_offering", "validate_offering",
    ]
    assert all(s.duration_ms >= 0 and s.started_at.endswith("Z") for s in resp.trace.stages)
    assert "Grades FR" in resp.reply and "j" in resp.reply


async def test_pipeline_stage_error_yields_partial_trace_and_pipeline_error() -> None:
    llm = _happy_llm()
    llm.parse_queue[2] = LlmRefusal("refused", category="general_harms")   # policy stage fails
    with pytest.raises(PipelineError) as exc:
        await run_pipeline("EU grades", llm=llm, mcp=_mcp())
    resp = exc.value.response
    assert resp.proposal is None and resp.mode == "4stage"
    names = [(s.name, s.status) for s in resp.trace.stages]
    assert names == [("decompose", "ok"), ("search", "ok"), ("policy", "error")]
    assert resp.trace.stages[2].error is not None and "LlmRefusal" in resp.trace.stages[2].error
    assert resp.reply.startswith("[error] policy")


async def test_pipeline_execute_flag_adds_skipped_execute_record() -> None:
    resp = await run_pipeline("EU grades", llm=_happy_llm(), mcp=_mcp(), execute=True)
    assert resp.executed is False
    assert (resp.trace.stages[-1].name == "execute"
            and "skipped" in resp.trace.stages[-1].input_summary)


def test_render_reply_lists_chain_and_rejections() -> None:
    proposal = ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id="a", name="A", why="fits")],
        justification="Because.",
        rejected=[RejectedCandidate(candidate_id="b", name="B", reason="US")],
    )
    text = render_reply(proposal)
    assert "data_source" in text and "A" in text and "fits" in text
    assert "Because." in text and "B" in text and "US" in text


async def test_pipeline_fills_a_caller_supplied_trace() -> None:
    from orchestrator.models import StageTrace

    trace = StageTrace()
    resp = await run_pipeline("EU grades", llm=_happy_llm(), mcp=_mcp(), trace=trace)
    assert resp.trace is trace and [s.name for s in trace.stages] == [
        "decompose", "search", "policy", "compose"]
