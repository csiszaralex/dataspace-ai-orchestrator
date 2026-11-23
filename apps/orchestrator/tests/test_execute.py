import json

import pytest

from orchestrator.execute import run_execute
from orchestrator.mcp_client import ToolError
from orchestrator.models import ChainLink, ChainProposal, PlannedWrite, StageRecord
from orchestrator.stages import StageError
from tests.fakes import FakeMcp

TOOLS = [
    {"name": n, "description": "", "input_schema": {"type": "object"}}
    for n in ("validate_offering", "register_offering", "patch_quality_score", "start_negotiation")
]
MANDATE = {
    "mandateId": "m",
    "version": "1",
    "status": "active",
    "validFrom": "2000-01-01",
    "validUntil": "2099-12-31",
    "allowedActions": ["register_offering", "start_negotiation"],
    "prohibitedActions": [],
    "maxWritesPerRun": 2,
    "requiresHumanApproval": True,
}


def _proposal() -> ChainProposal:
    return ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id="o1", name="O1", why="w")],
        justification="j",
        negotiation_plan=[
            PlannedWrite(
                tool="start_negotiation",
                arguments={"offeringId": "o1", "consumerId": "c", "purpose": "p"},
            ),
            PlannedWrite(
                tool="patch_quality_score", arguments={"resourceId": "dr1", "score": "0.7"}
            ),
            PlannedWrite(tool="register_offering", arguments={"name": "n", "description": "d"}),
            PlannedWrite(
                tool="start_negotiation",
                arguments={"offeringId": "o2", "consumerId": "c", "purpose": "p"},
            ),
        ],
    )


def _mcp(validator_status: str = "VALID", **overrides):  # type: ignore[no-untyped-def]
    handlers = {
        "validate_offering": lambda a: json.dumps({"overallStatus": validator_status}),
        "register_offering": lambda a: json.dumps({"created": {"_id": "new1"}}),
        "patch_quality_score": lambda a: json.dumps({"_id": a["resourceId"], "qualityScore": 0.7}),
        "start_negotiation": lambda a: json.dumps(
            {"_id": "n-" + a["offeringId"], "negotiationStatus": "Requested"}
        ),
    }
    handlers.update(overrides)
    return FakeMcp(TOOLS, handlers)


async def test_execute_runs_only_approved_steps_within_mandate() -> None:
    mcp = _mcp()
    record = StageRecord(name="execute", started_at="t")
    out = await run_execute(_proposal(), {0, 1, 2, 3}, mcp, record, MANDATE)
    statuses = [(r.step, r.status) for r in out.results]
    assert statuses == [(0, "done"), (1, "denied"), (2, "done"), (3, "denied")]
    assert "not in allowedActions" in out.results[1].detail
    assert "maxWritesPerRun=2" in out.results[3].detail
    assert (
        mcp.calls[0][0] == "validate_offering" and mcp.calls[0][1]["profile"] == "ds4s:AgentMandate"
    )
    assert [c[0] for c in mcp.calls[1:]] == ["start_negotiation", "register_offering"]
    assert record.tool_calls[0].name == "validate_offering" and len(record.tool_calls) == 3
    assert "n-o1" in out.results[0].detail


async def test_execute_skips_unapproved_and_records_tool_errors() -> None:
    mcp = _mcp(register_offering=lambda a: ToolError("catalogue-entry-invalid"))
    out = await run_execute(
        _proposal(), {2}, mcp, StageRecord(name="execute", started_at="t"), MANDATE
    )
    assert [r.status for r in out.results] == ["skipped", "skipped", "error", "skipped"]
    assert "catalogue-entry-invalid" in out.results[2].detail
    assert out.results[0].detail == "not approved by the human approver"


async def test_execute_all_steps_when_approved_is_none() -> None:
    out = await run_execute(
        _proposal(), None, _mcp(), StageRecord(name="execute", started_at="t"), MANDATE
    )
    assert [r.status for r in out.results] == ["done", "denied", "done", "denied"]


async def test_execute_refuses_without_write_tools() -> None:
    mcp = FakeMcp(
        [{"name": "validate_offering", "description": "", "input_schema": {}}],
        {"validate_offering": lambda a: json.dumps({"overallStatus": "VALID"})},
    )
    with pytest.raises(StageError, match="write tools unavailable"):
        await run_execute(
            _proposal(), None, mcp, StageRecord(name="execute", started_at="t"), MANDATE
        )


async def test_execute_refuses_invalid_or_unverifiable_mandate() -> None:
    with pytest.raises(StageError, match="mandate document is INVALID_MISSING_REQUIRED"):
        await run_execute(
            _proposal(),
            None,
            _mcp("INVALID_MISSING_REQUIRED"),
            StageRecord(name="execute", started_at="t"),
            MANDATE,
        )
    down = _mcp(validate_offering=lambda a: ToolError("validator down"))
    with pytest.raises(StageError, match="mandate could not be validated"):
        await run_execute(
            _proposal(), None, down, StageRecord(name="execute", started_at="t"), MANDATE
        )


async def test_result_id_is_taken_before_truncation() -> None:
    long_record = json.dumps({"_id": "n-o1", "terms": {"note": "x" * 2000}})
    mcp = _mcp(start_negotiation=lambda a: long_record)
    out = await run_execute(
        _proposal(), {0}, mcp, StageRecord(name="execute", started_at="t"), MANDATE
    )
    assert len(out.results[0].detail) < len(long_record)
    assert out.results[0].result_id == "n-o1"


async def test_result_id_is_none_without_a_top_level_id() -> None:
    mcp = _mcp(
        start_negotiation=lambda a: ToolError('{"error": "x", "_id": "n-o1"}'),
        register_offering=lambda a: "not json",
    )
    out = await run_execute(
        _proposal(), {0, 2}, mcp, StageRecord(name="execute", started_at="t"), MANDATE
    )
    assert [(r.status, r.result_id) for r in out.results if r.status != "skipped"] == [
        ("error", None), ("done", None),
    ]
