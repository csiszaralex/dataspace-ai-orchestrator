"""Runs the four stages in order, collecting a StageTrace."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from pydantic import BaseModel

from .contract import load_contract
from .execute import ExecutionOutput, run_execute
from .logging_config import get_logger
from .mandate import load_mandate, requires_approval
from .models import (
    ChainProposal,
    ContractView,
    ExecutionResult,
    PipelineResponse,
    StageRecord,
    StageTrace,
    now_stamp,
)
from .stages import LlmLike, McpLike, StageError
from .stages.compose import run_compose
from .stages.decompose import run_decompose
from .stages.policy import run_policy
from .stages.search import run_search

log = get_logger("orchestrator.pipeline")


class PipelineError(RuntimeError):
    """A stage failed; `response` carries the partial trace (HTTP 502 in main.py)."""

    def __init__(self, response: PipelineResponse) -> None:
        super().__init__(response.reply)
        self.response = response


async def _run_stage[T: BaseModel](
    name: str, trace: StageTrace, fn: Callable[[StageRecord], Awaitable[T]],
    proposal: ChainProposal | None = None,
) -> T:
    record = StageRecord(name=name, started_at=now_stamp())
    trace.stages.append(record)
    started = time.monotonic()
    log.info("=== stage %s ===", name)
    try:
        output = await fn(record)
    except Exception as exc:
        record.status, record.error = "error", f"{type(exc).__name__}: {exc}"
        record.duration_ms = int((time.monotonic() - started) * 1000)
        log.exception("stage %s failed", name)
        raise PipelineError(PipelineResponse(
            proposal=proposal, trace=trace, mode="4stage", executed=False,
            reply=f"[error] {name}: {record.error}",
        )) from exc
    record.status, record.output = "ok", output.model_dump(mode="json")
    record.duration_ms = int((time.monotonic() - started) * 1000)
    return output


def render_reply(proposal: ChainProposal, execution: Sequence[ExecutionResult] = ()) -> str:
    lines = ["Javasolt lánc / Proposed chain:"]
    lines += [f"  {i}. [{link.layer_role}] {link.name} ({link.candidate_id}) — {link.why}"
              for i, link in enumerate(proposal.chain, 1)]
    lines += ["", proposal.justification]
    if proposal.negotiation_plan:
        heading = "Planned steps:" if execution else "Planned steps (not executed):"
        lines += ["", f"Tervezett lépések / {heading}"]
        lines += [f"  - {w.tool} {w.arguments}" for w in proposal.negotiation_plan]
    if proposal.rejected:
        lines += ["", "Elutasítva / Rejected:"]
        lines += [f"  - {r.name} ({r.candidate_id}): {r.reason}" for r in proposal.rejected]
    if execution:
        lines += ["", "Végrehajtás / Execution:"]
        lines += [f"  {e.step}. {e.tool} → {e.status}: {e.detail}" for e in execution]
    return "\n".join(lines)


def _mandate(mandate: dict[str, Any] | None) -> dict[str, Any]:
    try:
        return mandate if mandate is not None else load_mandate()
    except (FileNotFoundError, ValueError, OSError) as exc:
        raise StageError(f"mandate unavailable: {exc}") from exc


async def _contract_or_none(negotiation_id: str, mcp: McpLike,
                            record: StageRecord) -> ContractView | None:
    """The contract view, or None: reading it never fails the stage that asks for it (after
    the execute stage's writes, a failure would invite a retry that repeats them)."""
    try:
        return await load_contract(negotiation_id, mcp, record)
    except Exception as exc:
        log.warning("contract view unavailable: %s: %s", type(exc).__name__, exc)
        return None


async def execute_proposal(
    response: PipelineResponse, *, mcp: McpLike, approved: set[int] | None,
    mandate: dict[str, Any] | None = None,
) -> PipelineResponse:
    """Append the execute stage to `response.trace` and fill `execution`/`executed`.
    Raises PipelineError (502) when the stage fails; the trace keeps the error record, the
    proposal stays on the error response. A previous informational/errored execute record
    (no results) is superseded, so a trace holds at most one execute record."""
    proposal = response.proposal
    assert proposal is not None
    stages = response.trace.stages
    while stages and stages[-1].name == "execute" and not (stages[-1].output or {}).get("results"):
        stages.pop()

    async def stage(record: StageRecord) -> ExecutionOutput:
        m = _mandate(mandate)
        if approved is None and requires_approval(m):
            record.input_summary = (
                "human approval required (mandate.requiresHumanApproval=true): "
                "approve steps with POST /jobs/{id}/execute"
            )
            return ExecutionOutput(results=[])
        output = await run_execute(proposal, approved, mcp, record, m)
        negotiation_id = next((r.result_id for r in output.results
                               if r.tool == "start_negotiation" and r.status == "done"
                               and r.result_id), None)
        if negotiation_id is not None:
            # The writes are done: a failed read must not fail the stage, or a retry would
            # repeat them. The read's tool calls stay visible in the record.
            response.contract = await _contract_or_none(negotiation_id, mcp, record)
        return output

    output = await _run_stage("execute", response.trace, stage, proposal=proposal)
    response.execution = output.results
    response.executed = any(r.status == "done" for r in output.results)
    response.reply = render_reply(proposal, output.results)
    return response


async def run_pipeline(
    user_message: str, *, llm: LlmLike, mcp: McpLike, execute: bool = False,
    trace: StageTrace | None = None, mandate: dict[str, Any] | None = None,
) -> PipelineResponse:
    trace = trace if trace is not None else StageTrace()
    schema = await _run_stage("decompose", trace, lambda r: run_decompose(user_message, llm, r))
    pool = await _run_stage("search", trace, lambda r: run_search(schema, llm, mcp, r))
    scored = await _run_stage(
        "policy", trace, lambda r: run_policy(pool, schema.policy, llm, mcp, r)
    )
    proposal = await _run_stage("compose", trace, lambda r: run_compose(schema, scored, llm, r))
    response = PipelineResponse(proposal=proposal, trace=trace, mode="4stage", executed=False,
                                reply=render_reply(proposal))
    if execute:
        await execute_proposal(response, mcp=mcp, approved=None, mandate=mandate)
    return response
