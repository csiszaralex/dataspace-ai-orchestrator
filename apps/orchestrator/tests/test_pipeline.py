import json
from pathlib import Path
from typing import Any

import pytest

from orchestrator.llm import LlmRefusal
from orchestrator.mandate import load_mandate
from orchestrator.models import (
    Candidate,
    CandidateDraft,
    CandidatePool,
    ChainLink,
    ChainProposal,
    ChainProposalDraft,
    ChainSchema,
    ExecutionResult,
    GlobalPolicy,
    LayerCandidates,
    LayerRequirement,
    PipelineResponse,
    PlannedArgument,
    PlannedWrite,
    PlannedWriteDraft,
    PolicyRanking,
    RankedItem,
    RejectedCandidate,
    StageRecord,
    StageTrace,
)
from orchestrator.pipeline import (
    PipelineError,
    execute_proposal,
    recorded_pool,
    render_reply,
    run_pipeline,
    run_stages,
)
from tests.fakes import (
    PRINCIPAL,
    FakeLlm,
    FakeMcp,
    catalogue_read_handlers,
    fake_message,
    negotiation_record,
    text_block,
    tool_use_block,
)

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
            {"overallStatus": "VALID", "shaclViolations": []} if "resourceId" in a or "profile" in a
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


async def test_pipeline_execute_with_approval_required_only_records_the_requirement() -> None:
    mandate = {"mandateId": "m", "version": "1", "status": "active", "validFrom": "2000-01-01",
               "validUntil": "2099-12-31", "allowedActions": ["register_offering"],
               "prohibitedActions": [], "maxWritesPerRun": 3, "requiresHumanApproval": True}
    resp = await run_pipeline(
        "EU grades", llm=_happy_llm(), mcp=_mcp(), execute=True, mandate=mandate,
    )
    assert resp.executed is False and resp.execution == []
    last = resp.trace.stages[-1]
    assert last.name == "execute" and last.status == "ok"
    assert "approval required" in last.input_summary
    assert [s.name for s in resp.trace.stages].count("execute") == 1
    assert last.output == {"results": []}


async def test_pipeline_execute_without_approval_requirement_runs_the_plan() -> None:
    llm = _happy_llm()
    llm.parse_queue[3] = ChainProposalDraft(
        chain=[ChainLink(layer_role="data_source", candidate_id="off1", name="Grades FR", why="w")],
        justification="j", rejected=[],
        negotiation_plan=[PlannedWriteDraft(tool="register_offering", arguments=[
            PlannedArgument(key="name", value="n"),
            PlannedArgument(key="description", value="d")])],
    )
    mcp = _mcp()
    mcp.add_tool("register_offering", lambda a: json.dumps({"created": {"_id": "new1"}}))
    mandate = {"mandateId": "m", "version": "1", "status": "active", "validFrom": "2000-01-01",
               "validUntil": "2099-12-31", "allowedActions": ["register_offering"],
               "prohibitedActions": [], "maxWritesPerRun": 3, "requiresHumanApproval": False}
    resp = await run_pipeline("EU grades", llm=llm, mcp=mcp, execute=True, mandate=mandate)
    assert resp.executed is True and [r.status for r in resp.execution] == ["done"]
    assert resp.trace.stages[-1].name == "execute" and resp.trace.stages[-1].status == "ok"


def test_render_reply_lists_chain_and_rejections() -> None:
    proposal = ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id="a", name="A", why="fits")],
        justification="Because.",
        rejected=[RejectedCandidate(candidate_id="b", name="B", reason="US")],
    )
    text = render_reply(proposal)
    assert "data_source" in text and "A" in text and "fits" in text
    assert "Because." in text and "B" in text and "US" in text


def test_render_reply_for_an_empty_chain_has_no_chain_list() -> None:
    proposal = ChainProposal(
        chain=[], justification="No eligible data source under the requested conditions.",
        rejected=[RejectedCandidate(candidate_id="b", name="B", reason="prohibits commercialize")],
    )
    text = render_reply(proposal)
    assert "Javasolt lánc" not in text and "Tervezett" not in text
    assert text.startswith("Nincs a feltételeknek megfelelő adatforrás")
    assert "No eligible data source under the requested conditions." in text
    assert "B (b): prohibits commercialize" in text


async def test_pipeline_fills_a_caller_supplied_trace() -> None:
    from orchestrator.models import StageTrace

    trace = StageTrace()
    resp = await run_pipeline("EU grades", llm=_happy_llm(), mcp=_mcp(), trace=trace)
    assert resp.trace is trace and [s.name for s in trace.stages] == [
        "decompose", "search", "policy", "compose"]


async def test_run_stages_from_a_start_point_skips_decompose_and_search() -> None:
    llm = _happy_llm()
    schema, pool_draft = llm.parse_queue[0], llm.parse_queue[1]
    assert isinstance(schema, ChainSchema) and isinstance(pool_draft, LayerCandidates)
    del llm.parse_queue[:2]
    llm.create_queue.clear()
    pool = CandidatePool(by_layer={"data_source": [Candidate(
        id="off1", kind="offering", name="Grades FR", summary="fits",
        source_tool="search_catalog", raw={"_id": "off1", "name": "Grades FR", "location": "FR"},
    )]})

    out = await run_stages("EU grades", llm=llm, mcp=_mcp(), start=(schema, pool))

    assert [s.name for s in out.trace.stages] == ["policy", "compose"]
    assert {c["stage"] for c in llm.parse_calls + llm.create_calls} == {"policy", "compose"}
    assert out.schema is schema and out.proposal.chain[0].candidate_id == "off1"


async def test_recorded_pool_is_the_pool_before_hydration() -> None:
    out = await run_stages("EU grades", llm=_happy_llm(), mcp=_mcp())

    pool = recorded_pool(out.trace)

    (candidate,) = pool.by_layer["data_source"]
    assert candidate.id == "off1" and "dataResources" not in candidate.raw
    assert "dataResources" in out.scored.items[0].candidate.raw


async def test_run_pipeline_and_run_stages_agree() -> None:
    response = await run_pipeline("EU grades", llm=_happy_llm(), mcp=_mcp())
    staged = await run_stages("EU grades", llm=_happy_llm(), mcp=_mcp())
    assert response.proposal == staged.proposal
    assert [s.name for s in response.trace.stages] == [s.name for s in staged.trace.stages]


def _response() -> PipelineResponse:
    proposal = ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id="a", name="A", why="w")],
        justification="j",
        negotiation_plan=[PlannedWrite(tool="register_offering",
                                       arguments={"name": "n", "description": "d"})])
    return PipelineResponse(proposal=proposal, trace=StageTrace(), mode="4stage",
                            executed=False, reply="r")


async def test_execute_proposal_failure_keeps_proposal_and_error_record() -> None:
    mandate = {"mandateId": "m", "requiresHumanApproval": False}
    with pytest.raises(PipelineError) as exc:
        await execute_proposal(_response(), mcp=_mcp(), approved={0}, mandate=mandate)
    last = exc.value.response.trace.stages[-1]
    assert last.name == "execute" and last.status == "error"
    assert last.error is not None and "write tools unavailable" in last.error
    assert exc.value.response.proposal is not None


async def test_execute_proposal_missing_mandate_file_is_a_stage_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    monkeypatch.setenv("AGENT_MANDATE_FILE", str(tmp_path / "nope.json"))
    load_mandate.cache_clear()
    try:
        with pytest.raises(PipelineError) as exc:
            await execute_proposal(_response(), mcp=_mcp(), approved={0})
    finally:
        load_mandate.cache_clear()
    last = exc.value.response.trace.stages[-1]
    assert last.status == "error" and last.error is not None
    assert "mandate unavailable" in last.error


async def test_execute_proposal_supersedes_earlier_resultless_execute_record() -> None:
    response = _response()
    mandate = {"mandateId": "m", "requiresHumanApproval": True}
    await execute_proposal(response, mcp=_mcp(), approved=None, mandate=mandate)
    with pytest.raises(PipelineError):
        await execute_proposal(response, mcp=_mcp(), approved={0}, mandate=mandate)
    assert [s.name for s in response.trace.stages] == ["execute"]
    assert response.trace.stages[0].status == "error"


def test_render_reply_with_execution_block_and_heading() -> None:
    proposal = _response().proposal
    assert proposal is not None
    plain = render_reply(proposal)
    assert "(not executed)" in plain and "Végrehajtás" not in plain
    text = render_reply(proposal, [ExecutionResult(
        step=0, tool="register_offering", arguments={}, status="done", detail="ok")])
    assert "Végrehajtás / Execution:" in text and "0. register_offering → done: ok" in text
    assert "(not executed)" not in text and "Planned steps:" in text


NEGOTIATION_MANDATE = {
    "mandateId": "m", "version": "1", "status": "active", "principal": PRINCIPAL,
    "validFrom": "2000-01-01", "validUntil": "2099-12-31",
    "allowedActions": ["start_negotiation"], "prohibitedActions": [], "maxWritesPerRun": 3,
    "requiresHumanApproval": True,
}


def _negotiation_response() -> PipelineResponse:
    proposal = ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id="a", name="A", why="w")],
        justification="j",
        negotiation_plan=[PlannedWrite(tool="start_negotiation", arguments={
            "offeringId": "a", "consumerId": PRINCIPAL, "purpose": "p"})] * 2)
    return PipelineResponse(proposal=proposal, trace=StageTrace(), mode="4stage",
                            executed=False, reply="r")


def _negotiation_mcp(handlers: dict[str, Any]) -> FakeMcp:
    mcp = FakeMcp([], {})
    for name, handler in handlers.items():
        mcp.add_tool(name, handler)
    mcp.add_tool("validate_offering", lambda a: json.dumps({"overallStatus": "VALID"}))
    return mcp


async def test_execute_loads_the_contract_of_the_first_started_negotiation() -> None:
    ids = iter(["n1", "n2"])
    handlers = catalogue_read_handlers(negotiation_record())
    handlers["start_negotiation"] = lambda a: json.dumps({"_id": next(ids), "reused": True})
    response = _negotiation_response()
    await execute_proposal(response, mcp=_negotiation_mcp(handlers), approved={0, 1},
                           mandate=NEGOTIATION_MANDATE)
    assert [r.result_id for r in response.execution] == ["n1", "n2"]
    assert response.contract is not None and response.contract.negotiation_id == "n1"
    record = response.trace.stages[-1]
    assert record.name == "execute" and "get_negotiation" in [t.name for t in record.tool_calls]


async def test_execute_keeps_its_results_when_the_contract_cannot_be_read() -> None:
    handlers = catalogue_read_handlers(negotiation_record())
    handlers["start_negotiation"] = lambda a: json.dumps({"_id": "ghost"})
    response = _negotiation_response()
    await execute_proposal(response, mcp=_negotiation_mcp(handlers), approved={0},
                           mandate=NEGOTIATION_MANDATE)
    assert response.executed is True and response.contract is None
    assert response.trace.stages[-1].status == "ok"


async def test_signature_stands_when_the_contract_refresh_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestrator import pipeline
    from orchestrator.contract import load_contract

    neg = negotiation_record()
    mcp = _negotiation_mcp(catalogue_read_handlers(neg))
    response = _negotiation_response()
    response.contract = await load_contract("n1", mcp, StageRecord(name="execute", started_at="t"))

    async def sign(negotiation_id: str, signer: str, mandate: dict[str, Any]) -> dict[str, Any]:
        neg["_id"] = "gone"   # the refresh after the signature cannot read the negotiation
        return negotiation_record(negotiationStatus="Signed", contract="http://cm/c1",
                                  signatures={"consumer": signer, "provider": "P"})

    monkeypatch.setattr(pipeline, "sign_negotiation", sign)
    mandate = {**NEGOTIATION_MANDATE, "humanApprover": "Approver"}
    await pipeline.sign_contract_for(response, mcp=mcp, mandate=mandate)
    assert response.contract is not None
    assert (response.contract.status, response.contract.signed_by,
            response.contract.contract_url) == ("Signed", "Approver", "http://cm/c1")
    (record,) = response.trace.stages
    assert record.name == "sign" and record.status == "ok"
    assert record.output == {"actor": "human", "signer": "Approver", "negotiation_id": "n1",
                             "status": "Signed"}


async def test_decline_stands_when_the_contract_refresh_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestrator import pipeline
    from orchestrator.contract import load_contract

    neg = negotiation_record()
    mcp = _negotiation_mcp(catalogue_read_handlers(neg))
    response = _negotiation_response()
    response.contract = await load_contract("n1", mcp, StageRecord(name="execute", started_at="t"))

    async def decline(negotiation_id: str, signer: str, mandate: dict[str, Any]) -> dict[str, Any]:
        neg["_id"] = "gone"   # the refresh after the decline cannot read the negotiation
        return negotiation_record(negotiationStatus="Declined", declinedBy=signer)

    monkeypatch.setattr(pipeline, "decline_negotiation", decline)
    mandate = {**NEGOTIATION_MANDATE, "humanApprover": "Approver"}
    await pipeline.decline_contract_for(response, mcp=mcp, mandate=mandate)
    assert response.contract is not None
    assert (response.contract.status, response.contract.signed_by,
            response.contract.contract_url) == ("Declined", None, None)
    (record,) = response.trace.stages
    assert record.name == "decline" and record.status == "ok"
    assert record.output == {"actor": "human", "signer": "Approver", "negotiation_id": "n1",
                             "status": "Declined"}


async def test_execute_keeps_its_results_when_the_negotiation_record_is_malformed() -> None:
    malformed = negotiation_record(terms={"policies": [{"permission": 5}]})
    handlers = catalogue_read_handlers(malformed)
    handlers["start_negotiation"] = lambda a: json.dumps({"_id": "n1"})
    response = _negotiation_response()
    await execute_proposal(response, mcp=_negotiation_mcp(handlers), approved={0},
                           mandate=NEGOTIATION_MANDATE)
    assert [r.status for r in response.execution] == ["done", "skipped"]
    assert response.executed is True and response.contract is None
    assert response.trace.stages[-1].status == "ok"
