import json
from typing import Any

import pytest

from orchestrator.exchange import refresh_exchange, run_exchange, writes_sent
from orchestrator.mcp_client import ToolError
from orchestrator.models import (
    ContractView,
    ExchangeResult,
    ExecutionResult,
    PipelineResponse,
    StageRecord,
    StageTrace,
)
from orchestrator.stages import StageError
from tests.fakes import PRINCIPAL, FakeMcp

MANDATE = {
    "mandateId": "m", "version": "1", "status": "active", "principal": PRINCIPAL,
    "validFrom": "2000-01-01", "validUntil": "2099-12-31",
    "allowedActions": ["start_negotiation", "request_data_exchange"],
    "prohibitedActions": ["sign_contract", "transfer_data"], "maxWritesPerRun": 6,
}
TOOLS = [{"name": n, "description": "", "input_schema": {"type": "object"}}
         for n in ("validate_offering", "request_data_exchange", "get_exchange_result")]
DELIVERED = {"verdict": "delivered", "pdcStatus": "IMPORT_SUCCESS", "reason": "",
             "recordCount": 3, "byteSize": 120, "sample": [{"grade": 5}]}


def contract(**overrides: Any) -> ContractView:
    fields: dict[str, Any] = {
        "negotiation_id": "n1", "status": "Signed", "exchangeable": True,
        "not_exchangeable_reason": "", "provider_id": "p", "provider_name": "P",
        "consumer_id": PRINCIPAL, "consumer_name": "C", "provider_offering_name": "PO",
        "consumer_offering_name": "CO", "valid_from": None, "valid_until": None,
        "max_access": None,
        "permitted": ["use"], "prohibited": [], "provider_decision_simulated": True,
        "signed_by": "S", "contract_url": "http://cm/c1",
    }
    return ContractView(**(fields | overrides))


def _mcp(result: object = DELIVERED, **overrides: Any) -> FakeMcp:
    handlers = {
        "validate_offering": lambda a: json.dumps({"overallStatus": "VALID"}),
        "request_data_exchange": lambda a: json.dumps({"dataExchangeId": "x1",
                                                       "contract": "http://cm/c1"}),
        "get_exchange_result": lambda a: json.dumps(result),
    }
    return FakeMcp(TOOLS, handlers | overrides)


def _record() -> StageRecord:
    return StageRecord(name="exchange", started_at="t")


def _exchange(verdict: str, data_exchange_id: str | None = "x1") -> ExchangeResult:
    return ExchangeResult(requested_at="2026-11-23T10:00:00Z", data_exchange_id=data_exchange_id,
                          verdict=verdict, pdc_status="", reason="", record_count=None,  # type: ignore[arg-type]
                          byte_size=None, sample=[])


def _response(execution: list[str], exchanges: list[str]) -> PipelineResponse:
    return PipelineResponse(
        proposal=None, trace=StageTrace(), mode="4stage", executed=True, reply="r",
        execution=[ExecutionResult(step=i, tool="start_negotiation", status=s, detail="")  # type: ignore[arg-type]
                   for i, s in enumerate(execution)],
        exchanges=[_exchange(v) for v in exchanges],
    )


async def test_wrong_principal_is_blocked_without_a_tool_call() -> None:
    mcp = _mcp()
    result = await run_exchange(contract(consumer_id="aaaaaaaaaaaaaaaaaaaa0008"), 0, mcp,
                                _record(), MANDATE)
    assert result.verdict == "blocked" and mcp.calls == []
    assert "principal" in result.reason and result.data_exchange_id is None


async def test_limit_counts_sent_calls_of_both_phases() -> None:
    response = _response(["done", "done", "error", "denied", "skipped"],
                         ["delivered", "denied", "failed", "blocked"])
    assert writes_sent(response) == 6
    mcp = _mcp()
    result = await run_exchange(contract(), writes_sent(response), mcp, _record(), MANDATE)
    assert result.verdict == "blocked" and "maxWritesPerRun=6" in result.reason
    assert [name for name, _ in mcp.calls] == ["validate_offering"]
    assert writes_sent(_response(["done"], ["blocked", "pending"])) == 2


async def test_delivered_and_denied_results_carry_the_tool_fields() -> None:
    record = _record()
    mcp = _mcp()
    delivered = await run_exchange(contract(), 0, mcp, record, MANDATE)
    assert (delivered.verdict, delivered.data_exchange_id, delivered.pdc_status) == (
        "delivered", "x1", "IMPORT_SUCCESS")
    assert (delivered.record_count, delivered.byte_size, delivered.sample) == (
        3, 120, [{"grade": 5}])
    assert delivered.requested_at.endswith("Z") and len(delivered.requested_at) == 20
    assert [name for name, _ in mcp.calls] == [
        "validate_offering", "request_data_exchange", "get_exchange_result"]
    assert mcp.calls[1][1] == {"negotiationId": "n1"}
    assert mcp.calls[2][1]["dataExchangeId"] == "x1"
    assert [t.name for t in record.tool_calls] == [name for name, _ in mcp.calls]

    denied = await run_exchange(contract(), 1, _mcp({
        "verdict": "denied", "reason": "The policies can't be verified",
        "pdcStatus": "IMPORT_SUCCESS", "recordCount": None, "byteSize": None, "sample": []}),
        _record(), MANDATE)
    assert (denied.verdict, denied.pdc_status, denied.reason) == (
        "denied", "IMPORT_SUCCESS", "The policies can't be verified")
    assert denied.record_count is None and denied.byte_size is None


async def test_null_pdc_status_becomes_empty() -> None:
    pending = {"verdict": "pending", "pdcStatus": None, "reason": "waiting",
               "recordCount": None, "byteSize": None, "sample": []}
    result = await run_exchange(contract(), 0, _mcp(pending), _record(), MANDATE)
    assert (result.verdict, result.pdc_status) == ("pending", "")


async def test_tool_error_becomes_failed() -> None:
    unreachable = ToolError(json.dumps({"error": "pdc-unreachable", "message": "ECONNREFUSED"}))
    mcp = _mcp(request_data_exchange=lambda a: unreachable)
    result = await run_exchange(contract(), 0, mcp, _record(), MANDATE)
    assert result.verdict == "failed" and result.data_exchange_id is None
    assert "pdc-unreachable" in result.reason
    assert "get_exchange_result" not in [name for name, _ in mcp.calls]


async def test_result_read_error_after_a_sent_request_stays_pending() -> None:
    mcp = _mcp(get_exchange_result=lambda a: ToolError("pdc-unreachable: inbox down"))
    result = await run_exchange(contract(), 0, mcp, _record(), MANDATE)
    assert (result.verdict, result.data_exchange_id) == ("pending", "x1")
    assert "inbox down" in result.reason


async def test_missing_exchange_tool_or_invalid_mandate_is_a_stage_error() -> None:
    no_tool = FakeMcp(TOOLS[:1], {"validate_offering": lambda a: "{}"})
    with pytest.raises(StageError, match="request_data_exchange"):
        await run_exchange(contract(), 0, no_tool, _record(), MANDATE)
    assert no_tool.calls == []
    invalid = _mcp(validate_offering=lambda a: json.dumps({"overallStatus": "INVALID"}))
    with pytest.raises(StageError, match="mandate document is INVALID"):
        await run_exchange(contract(), 0, invalid, _record(), MANDATE)
    assert [name for name, _ in invalid.calls] == ["validate_offering"]


async def test_refresh_only_reads_the_result_and_keeps_id_and_time() -> None:
    earlier = _exchange("pending")
    mcp = _mcp()
    refreshed = await refresh_exchange(earlier, mcp, _record())
    assert [name for name, _ in mcp.calls] == ["get_exchange_result"]
    assert (refreshed.verdict, refreshed.record_count) == ("delivered", 3)
    assert (refreshed.requested_at, refreshed.data_exchange_id) == (
        earlier.requested_at, earlier.data_exchange_id)
