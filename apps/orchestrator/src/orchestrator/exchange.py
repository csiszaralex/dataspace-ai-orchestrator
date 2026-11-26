"""The data exchange of a signed contract, requested by the agent under its mandate.

The agent never signs (human_actions.sign_negotiation does, for a person). The exchange runs
between the two connectors: `request_data_exchange` starts it, `get_exchange_result` reads
its outcome and the consumer inbox summary. Only that summary passes through the
orchestrator (record count, byte size and the inbox's sample rows, kept in
ExchangeResult.sample and the job view), never the exchanged body. The request is a write: it
counts against the mandate's maxWritesPerRun together with the execute stage's writes."""

from __future__ import annotations

import json
from typing import Any, get_args

from .contract import is_principal_party
from .logging_config import get_logger
from .mandate import assert_mandate_valid, check_write
from .models import (
    EXCHANGE_TOOL,
    ContractView,
    ExchangeResult,
    ExchangeToolVerdict,
    ExchangeVerdict,
    PipelineResponse,
    StageRecord,
    now_stamp,
)
from .stages import McpLike, StageError, call_recorded

log = get_logger("orchestrator.exchange")

RESULT_TOOL = "get_exchange_result"
_TOOL_VERDICTS: frozenset[str] = frozenset(get_args(ExchangeToolVerdict))


def writes_sent(response: PipelineResponse) -> int:
    """Writes that reached the catalogue or a connector in this job: every executed call,
    errored ones too (run_execute counts them the same way), and every exchange request that
    was not blocked before sending."""
    executed = sum(1 for r in response.execution if r.status in ("done", "error"))
    requested = sum(1 for e in response.exchanges if e.verdict != "blocked")
    return executed + requested


def _without_summary(verdict: ExchangeVerdict, reason: str, requested_at: str,
                     data_exchange_id: str | None = None) -> ExchangeResult:
    return ExchangeResult(requested_at=requested_at, data_exchange_id=data_exchange_id,
                          verdict=verdict, pdc_status="", reason=reason, record_count=None,
                          byte_size=None, sample=[])


def _json_object(text: str, is_error: bool) -> dict[str, Any] | None:
    if is_error:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _optional_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


async def _read_result(data_exchange_id: str, requested_at: str, mcp: McpLike,
                       record: StageRecord, arguments: dict[str, Any]) -> ExchangeResult:
    """The tool's summary; a read failure leaves the exchange `pending` with the error text."""
    text, is_error = await call_recorded(
        RESULT_TOOL, {"dataExchangeId": data_exchange_id, **arguments}, mcp, record)
    payload = _json_object(text, is_error)
    verdict = (payload or {}).get("verdict")
    if payload is None or verdict not in _TOOL_VERDICTS:
        return _without_summary("pending", text, requested_at, data_exchange_id)
    sample = payload.get("sample")
    return ExchangeResult(
        requested_at=requested_at, data_exchange_id=data_exchange_id, verdict=verdict,
        pdc_status=str(payload.get("pdcStatus") or ""), reason=str(payload.get("reason") or ""),
        record_count=_optional_int(payload.get("recordCount")),
        byte_size=_optional_int(payload.get("byteSize")),
        sample=[s for s in sample if isinstance(s, dict)] if isinstance(sample, list) else [],
    )


async def run_exchange(contract: ContractView, writes_so_far: int, mcp: McpLike,
                       record: StageRecord, mandate: dict[str, Any]) -> ExchangeResult:
    record.input_summary = (f"exchange of negotiation {contract.negotiation_id}; "
                            f"{writes_so_far} writes sent so far")
    if not is_principal_party(contract, mandate):
        return _without_summary(
            "blocked", f"consumer {contract.consumer_id} is not the mandate principal",
            now_stamp())
    if EXCHANGE_TOOL not in {t["name"] for t in await mcp.list_tools()}:
        raise StageError(f"{EXCHANGE_TOOL} is unavailable (CATALOG_WRITE_ENABLED=false, "
                         "non-stub catalogue or consumer PDC not configured)")
    await assert_mandate_valid(mandate, mcp, record)
    decision = check_write(mandate, EXCHANGE_TOOL, writes_so_far)
    if not decision.allowed:
        return _without_summary("blocked", decision.reason, now_stamp())

    requested_at = now_stamp()
    text, is_error = await call_recorded(EXCHANGE_TOOL, {"negotiationId": contract.negotiation_id},
                                         mcp, record)
    data_exchange_id = (_json_object(text, is_error) or {}).get("dataExchangeId")
    if not isinstance(data_exchange_id, str) or not data_exchange_id:
        return _without_summary("failed", text, requested_at)
    # The tool waits for a final verdict, up to its own default (`DEFAULT_WAIT_SECONDS`,
    # apps/mcp-server/src/tools/exchange.ts).
    result = await _read_result(data_exchange_id, requested_at, mcp, record, {})
    log.info("exchange %s: %s", data_exchange_id, result.verdict)
    return result


async def refresh_exchange(result: ExchangeResult, mcp: McpLike,
                           record: StageRecord) -> ExchangeResult:
    """Read the current outcome once, without waiting; keeps `requested_at` and
    `data_exchange_id`. Not a write."""
    if result.data_exchange_id is None:
        return result
    record.input_summary = f"refresh of exchange {result.data_exchange_id}"
    return await _read_result(result.data_exchange_id, result.requested_at, mcp, record,
                              {"waitSeconds": 0})
