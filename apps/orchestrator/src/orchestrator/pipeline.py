"""Runs the four stages in order, collecting a StageTrace."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel

from .contract import is_principal_party, load_contract, optional_str
from .exchange import refresh_exchange, run_exchange, writes_sent
from .execute import ExecutionOutput, run_execute
from .human_actions import SignError, decline_negotiation, sign_negotiation
from .logging_config import get_logger
from .mandate import load_mandate, requires_approval
from .models import (
    CandidatePool,
    ChainProposal,
    ChainSchema,
    ContractView,
    ExchangeResult,
    ExecutionResult,
    PipelineResponse,
    ScoredCandidates,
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
    if proposal.chain:
        lines = ["Javasolt lánc / Proposed chain:"]
        lines += [f"  {i}. [{link.layer_role}] {link.name} ({link.candidate_id}) — {link.why}"
                  for i, link in enumerate(proposal.chain, 1)]
        lines += ["", proposal.justification]
    else:   # no eligible data source: nothing to propose, only the reason and the exclusions
        lines = ["Nincs a feltételeknek megfelelő adatforrás / No eligible data source:",
                 proposal.justification]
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


class HumanActionOutput(BaseModel):
    actor: Literal["human"] = "human"
    signer: str
    negotiation_id: str
    status: str


HumanCall = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]
ApplyAnswer = Callable[[ContractView, dict[str, Any], str], ContractView]


async def _human_action_for(
    response: PipelineResponse, name: str, doing: str, call: HumanCall, apply: ApplyAnswer, *,
    mcp: McpLike, mandate: dict[str, Any] | None,
) -> PipelineResponse:
    """Append the `name` stage: a human action on the contract (sign or decline), a direct
    call to the catalogue (human_actions) with no model and no MCP tool involved. The
    catalogue's answer is applied to the view first, then the view is refreshed through the
    read tools. Raises PipelineError (502) when the action fails; the stored negotiation is
    then unchanged and the action may be retried. A 409 from the catalogue may mean an earlier
    action whose answer was lost, so the view is refreshed before the stage fails and then
    shows the real status. An earlier errored record of the same stage is superseded, so a
    trace holds at most one such record."""
    contract = response.contract
    assert contract is not None
    stages = response.trace.stages
    stages[:] = [s for s in stages if not (s.name == name and s.status == "error")]

    async def stage(record: StageRecord) -> HumanActionOutput:
        m = _mandate(mandate)
        if not is_principal_party(contract, m):
            raise StageError(f"consumer {contract.consumer_id} is not the mandate principal")
        signer = str(m.get("humanApprover") or "")
        record.input_summary = f"human {doing}: negotiation {contract.negotiation_id}"
        try:
            answer = await call(contract.negotiation_id, signer, m)
        except SignError as exc:
            if exc.status == 409:
                current = await _contract_or_none(contract.negotiation_id, mcp, record)
                response.contract = current or response.contract
            raise StageError(f"{doing} failed: {exc}") from exc
        response.contract = apply(contract, answer, signer)
        # The action stands even if this refresh fails: a retry would meet a closed record.
        refreshed = await _contract_or_none(contract.negotiation_id, mcp, record)
        response.contract = refreshed or response.contract
        return HumanActionOutput(signer=signer, negotiation_id=contract.negotiation_id,
                                 status=response.contract.status)

    await _run_stage(name, response.trace, stage, proposal=response.proposal)
    return response


def _status_of(contract: ContractView, answer: dict[str, Any]) -> str:
    return str(answer.get("negotiationStatus") or contract.status)


def _signed(contract: ContractView, answer: dict[str, Any], signer: str) -> ContractView:
    signatures = answer.get("signatures")
    consumer_signature = signatures.get("consumer") if isinstance(signatures, dict) else None
    return contract.model_copy(update={
        "status": _status_of(contract, answer),
        "signed_by": optional_str(consumer_signature) or signer,
        "contract_url": optional_str(answer.get("contract")),
    })


def _declined(contract: ContractView, answer: dict[str, Any], signer: str) -> ContractView:
    # No signature and no contract: signed_by and contract_url stay as SignatureReady left them.
    return contract.model_copy(update={"status": _status_of(contract, answer)})


async def sign_contract_for(
    response: PipelineResponse, *, mcp: McpLike, mandate: dict[str, Any] | None = None,
) -> PipelineResponse:
    """Append the `sign` stage: the human approver signs the contract
    (human_actions.sign_negotiation); see _human_action_for."""
    return await _human_action_for(response, "sign", "signing", sign_negotiation, _signed,
                                   mcp=mcp, mandate=mandate)


async def decline_contract_for(
    response: PipelineResponse, *, mcp: McpLike, mandate: dict[str, Any] | None = None,
) -> PipelineResponse:
    """Append the `decline` stage: the human approver declines to sign, the negotiation
    becomes Declined and no contract is written (human_actions.decline_negotiation); see
    _human_action_for."""
    return await _human_action_for(response, "decline", "declining", decline_negotiation,
                                   _declined, mcp=mcp, mandate=mandate)


async def exchange_for(
    response: PipelineResponse, *, mcp: McpLike, mandate: dict[str, Any] | None = None,
) -> PipelineResponse:
    """Append one `exchange` stage and its result to `response.exchanges`; every attempt keeps
    its own record. Raises PipelineError (502) when the stage fails."""
    contract = response.contract
    assert contract is not None

    async def stage(record: StageRecord) -> ExchangeResult:
        return await run_exchange(contract, writes_sent(response), mcp, record,
                                  _mandate(mandate))

    result = await _run_stage("exchange", response.trace, stage, proposal=response.proposal)
    response.exchanges.append(result)
    return response


def _refreshes(record: StageRecord, data_exchange_id: str) -> bool:
    """An `exchange_refresh` record of this exchange: by its output, or (for an errored
    record without output) by the id its tool call was made with."""
    if record.name != "exchange_refresh":
        return False
    if (record.output or {}).get("data_exchange_id") == data_exchange_id:
        return True
    return any(t.arguments.get("dataExchangeId") == data_exchange_id for t in record.tool_calls)


async def refresh_exchange_for(
    response: PipelineResponse, data_exchange_id: str, *, mcp: McpLike,
) -> PipelineResponse:
    """Re-read the outcome of one exchange in an `exchange_refresh` stage record (a read, not
    a write) and replace that entry of `response.exchanges`. The previous refresh record of
    the same exchange is superseded, so the trace holds at most one per exchange."""
    index = next(i for i, e in enumerate(response.exchanges)
                 if e.data_exchange_id == data_exchange_id)
    stages = response.trace.stages
    stages[:] = [s for s in stages if not _refreshes(s, data_exchange_id)]

    async def stage(record: StageRecord) -> ExchangeResult:
        return await refresh_exchange(response.exchanges[index], mcp, record)

    response.exchanges[index] = await _run_stage("exchange_refresh", response.trace, stage,
                                                 proposal=response.proposal)
    return response


@dataclass(frozen=True)
class StagedOutput:
    """The outputs of the four stages and the trace they were recorded in."""

    schema: ChainSchema
    scored: ScoredCandidates
    proposal: ChainProposal
    trace: StageTrace


async def run_stages(
    user_message: str, *, llm: LlmLike, mcp: McpLike, trace: StageTrace | None = None,
    start: tuple[ChainSchema, CandidatePool] | None = None,
) -> StagedOutput:
    """Run decompose, search, policy and compose into `trace`. With `start` (a decompose
    output and a candidate pool) decompose and search are skipped and get no record. The
    policy stage hydrates the pool's candidates in place, so pass a pool of its own (see
    recorded_pool). Raises PipelineError when a stage fails."""
    trace = trace if trace is not None else StageTrace()
    if start is None:
        schema = await _run_stage("decompose", trace,
                                  lambda r: run_decompose(user_message, llm, r))
        pool = await _run_stage("search", trace, lambda r: run_search(schema, llm, mcp, r))
    else:
        schema, pool = start
    scored = await _run_stage(
        "policy", trace, lambda r: run_policy(pool, schema.policy, llm, mcp, r)
    )
    proposal = await _run_stage("compose", trace, lambda r: run_compose(schema, scored, llm, r))
    return StagedOutput(schema=schema, scored=scored, proposal=proposal, trace=trace)


def recorded_pool(trace: StageTrace) -> CandidatePool:
    """A fresh copy of the candidate pool the search stage produced, rebuilt from the `search`
    record's output: the pool as it was before the policy stage hydrated any candidate."""
    record = next((s for s in trace.stages if s.name == "search" and s.output is not None),
                  None)
    if record is None:
        raise ValueError("the trace has no search record with an output")
    return CandidatePool.model_validate(record.output)


async def run_pipeline(
    user_message: str, *, llm: LlmLike, mcp: McpLike, execute: bool = False,
    trace: StageTrace | None = None, mandate: dict[str, Any] | None = None,
) -> PipelineResponse:
    staged = await run_stages(user_message, llm=llm, mcp=mcp, trace=trace)
    proposal = staged.proposal
    response = PipelineResponse(proposal=proposal, trace=staged.trace, mode="4stage",
                                executed=False, reply=render_reply(proposal))
    if execute and proposal.chain:   # an empty chain has nothing to execute
        await execute_proposal(response, mcp=mcp, approved=None, mandate=mandate)
    return response
