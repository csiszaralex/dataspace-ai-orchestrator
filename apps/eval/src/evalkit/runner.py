"""One measured run of one scenario in one configuration.

`run_one` never raises for a failure of the measured system. A run the system under test did
not finish (a stage rejected its model output, or the agent ran out of turns) is a scored
ResultRow that fails; every other exception becomes an `ErrorRow` that carries the model calls
made before it. Cancellation (`asyncio.CancelledError`,
`KeyboardInterrupt`) is not caught. The cost of a run is left to the caller: `run_one` never
touches the ledger, so `cost_usd` stays at its default on both row kinds.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from orchestrator.agent import run_agent_recorded
from orchestrator.llm import LlmError, LlmRefusal, StageModels
from orchestrator.models import (
    SINGLE_SHOT_RECORD,
    CandidatePool,
    ChainSchema,
    LlmCall,
    StageRecord,
    StageTrace,
    now_stamp,
)
from orchestrator.pipeline import (
    PipelineError,
    StagedOutput,
    recorded_pool,
    render_reply,
    run_stages,
)
from orchestrator.stages import LlmLike, McpLike, StageError

from evalkit.checks import (
    RUN_COMPLETED,
    check_reply_ids,
    check_staged,
    exclusion_outcomes,
    failed_run_checks,
    passed,
)
from evalkit.configs import CONFIGS, ConfigSpec, NoValidatorMcp, TransportWatch
from evalkit.rows import ErrorRow, FailureClass, ResultRow, RunKey
from evalkit.scenarios import Scenario
from evalkit.seed_index import SeedIndex

TRUNCATED_STOP = "max_tokens"
MAX_TURNS_FAILURE = "the single-shot agent reached MAX_TURNS without a final answer"
# The configurations another one forks from: a successful run of these yields a fork point.
FORK_SOURCES: frozenset[str] = frozenset(
    spec.fork_of for spec in CONFIGS.values() if spec.fork_of is not None)


@dataclass(frozen=True)
class ForkPoint:
    """Where K2 starts: K1's decompose output and the search stage's recorded pool as JSON.
    K2 rebuilds its pool from `pool_json` on every run, because the policy stage extends the
    candidates of the pool it is given in place."""

    schema: ChainSchema
    pool_json: dict[str, Any]   # recorded_pool(trace).model_dump()


def fork_point_from_trace(trace: Mapping[str, Any]) -> ForkPoint:
    """The fork point of a finished, successful K1 run rebuilt from its stored trace
    (`RunOutcome.trace` as JSON): the decompose record's output as `ChainSchema` and the
    search record's pool (`recorded_pool`), as `_four_stage` builds it in memory. Raises
    ValueError when the trace lacks either output."""
    stages = StageTrace.model_validate({"stages": trace.get("stages", [])})
    decompose = next((s for s in stages.stages if s.name == "decompose" and s.output is not None),
                     None)
    if decompose is None:
        raise ValueError("the trace has no decompose record with an output")
    return ForkPoint(schema=ChainSchema.model_validate(decompose.output),
                     pool_json=recorded_pool(stages).model_dump())


@dataclass
class RunOutcome:
    row: ResultRow | None
    error: ErrorRow | None
    trace: dict[str, Any]          # the StageTrace JSON plus scenario_id, config and rep
    fork_point: ForkPoint | None   # a finished, successful K1 run only
    staged: StagedOutput | None    # a finished, successful four-stage run only


@dataclass(frozen=True)
class _Measured:
    """What a finished run gives the row builder."""

    checks: dict[str, bool | None]
    exclusions: dict[str, str]
    reply: str
    staged: StagedOutput | None
    fork_point: ForkPoint | None
    failure: str | None = None   # set when the system under test did not finish the run


class _HarnessError(RuntimeError):
    """A precondition of the run itself failed (for example K2 without a fork point)."""


def _calls(trace: StageTrace) -> list[LlmCall]:
    return [call for stage in trace.stages for call in stage.llm_calls]


def _failure_class(exc: Exception) -> FailureClass:
    """The error class of an exception that ended a run (a scored StageError never gets
    here). A PipelineError is classed by the exception the failed stage raised."""
    cause = exc.__cause__ if isinstance(exc, PipelineError) else exc
    if isinstance(cause, TimeoutError):
        return "timeout"
    if isinstance(cause, LlmRefusal):
        return "refusal"
    if isinstance(cause, LlmError):
        return "api_error"
    return "harness_error"


def _served_mismatch(calls: list[LlmCall]) -> list[LlmCall]:
    """Calls answered by a model that is neither the requested one nor a dated snapshot of it
    (`<requested>-<suffix>`), without the fallback marker that would explain it."""
    return [c for c in calls if not c.fallback_used and c.model != c.requested_model
            and not c.model.startswith(c.requested_model + "-")]


async def _stages(scenario: Scenario, config: ConfigSpec, *, llm: LlmLike, mcp: McpLike,
                  fork: ForkPoint | None, trace: StageTrace,
                  ) -> tuple[StagedOutput, CandidatePool]:
    """The staged output and the pool the checks judge it against."""
    if config.fork_of is None:
        out = await run_stages(scenario.text, llm=llm, mcp=mcp, trace=trace)
        return out, recorded_pool(out.trace)
    if fork is None:
        raise _HarnessError(f"{config.name} needs a fork point from {config.fork_of}")
    # A fresh pool on every run: never a pool object another run has hydrated.
    pool = CandidatePool.model_validate(fork.pool_json)
    out = await run_stages(scenario.text, llm=llm, mcp=mcp, trace=trace,
                           start=(fork.schema, pool))
    # The pool the checks see: the fork point's, as a forked trace has no search record.
    return out, CandidatePool.model_validate(fork.pool_json)


async def _four_stage(scenario: Scenario, config: ConfigSpec, *, llm: LlmLike, mcp: McpLike,
                      seed: SeedIndex, fork: ForkPoint | None, trace: StageTrace) -> _Measured:
    try:
        out, checked = await _stages(scenario, config, llm=llm, mcp=mcp, fork=fork, trace=trace)
    except PipelineError as exc:
        # A StageError of the four stages is the system under test rejecting its own model
        # output (today `run_decompose`: no layers; `run_compose`: an empty chain, or a link
        # to an unknown or excluded candidate): a scored failure, not an error row.
        if not isinstance(exc.__cause__, StageError):
            raise
        failed = exc.response.trace.stages[-1]
        return _Measured(checks=failed_run_checks(), exclusions={}, reply=exc.response.reply,
                         staged=None, fork_point=None,
                         failure=f"{failed.name}: {failed.error}")
    checks = check_staged(scenario, out, checked, seed)
    point = (ForkPoint(schema=out.schema, pool_json=recorded_pool(out.trace).model_dump())
             if config.name in FORK_SOURCES else None)
    return _Measured(checks=checks, exclusions=dict(exclusion_outcomes(scenario, out, checked)),
                     reply=render_reply(out.proposal), staged=out, fork_point=point)


async def _single_shot(scenario: Scenario, *, llm: LlmLike, mcp: McpLike, seed: SeedIndex,
                       trace: StageTrace) -> _Measured:
    record = StageRecord(name=SINGLE_SHOT_RECORD, started_at=now_stamp())
    trace.stages.append(record)
    started = time.monotonic()
    try:
        result = await run_agent_recorded(scenario.text, llm=llm, mcp=mcp, record=record)
    except Exception as exc:
        record.status, record.error = "error", f"{type(exc).__name__}: {exc}"
        raise
    finally:
        record.duration_ms = int((time.monotonic() - started) * 1000)
    checks = check_reply_ids(result.reply, seed)
    if result.completed:
        record.status = "ok"
        return _Measured(checks=checks, exclusions={}, reply=result.reply, staged=None,
                         fork_point=None)
    # The baseline ran out of turns: a scored failure, judged on its partial reply.
    record.status, record.error = "error", MAX_TURNS_FAILURE
    checks[RUN_COMPLETED] = False
    return _Measured(checks=checks, exclusions={}, reply=result.reply, staged=None,
                     fork_point=None, failure=MAX_TURNS_FAILURE)


def _misconfigured(calls: list[LlmCall], models: StageModels) -> list[str]:
    """Calls whose requested model is not the one the configuration assigns to their stage
    (`StageModels.for_stage`)."""
    wrong: list[str] = []
    for c in calls:
        try:
            expected = models.for_stage(c.stage)
        except KeyError:
            expected = "<no such stage>"
        if c.requested_model != expected:
            wrong.append(f"{c.stage}: requested {c.requested_model}, configured {expected}")
    return wrong


async def run_one(scenario: Scenario, config: ConfigSpec, rep: int, *, mcp: McpLike,
                  seed: SeedIndex, llm_factory: Callable[[StageModels], LlmLike],
                  fork: ForkPoint | None = None, timeout_s: float = 600.0,
                  block: str = "scenarios") -> RunOutcome:
    """Run `scenario` once in `config` and judge it. K2 (`fork_of` set) needs `fork`, the
    fork point of the same repetition's K1 run, and calls the MCP server through
    `NoValidatorMcp`; `forked_from` of its row is that K1 run's key.

    The outcome, in this order of precedence: `tool_transport` when a tool call failed to
    reach its tool (`configs.TransportWatch`), whatever else the run produced; the class of
    the exception that ended the run (`_failure_class`); `harness_error` when a call
    requested another model than the configuration assigns to its stage;
    `served_model_mismatch`; otherwise a ResultRow, with `run_completed` False and `failure`
    set when the system under test did not finish. A `timeout` row may lack the call that
    was in flight: it was cancelled before `LlmClient` could record it."""
    key = RunKey(scenario_id=scenario.id, config=config.name, rep=rep)
    trace = StageTrace()
    watch = TransportWatch(mcp if config.validator else NoValidatorMcp(mcp))
    started = time.monotonic()

    def outcome(row: ResultRow | None = None, error: ErrorRow | None = None,
                measured: _Measured | None = None) -> RunOutcome:
        payload = {"scenario_id": scenario.id, "config": config.name, "rep": rep,
                   **trace.model_dump(mode="json")}
        return RunOutcome(row=row, error=error, trace=payload,
                          fork_point=measured.fork_point if measured else None,
                          staged=measured.staged if measured else None)

    def failed(failure: FailureClass, detail: str) -> RunOutcome:
        return outcome(error=ErrorRow(key=key, block=block, failure_class=failure,
                                      detail=detail, calls=_calls(trace)))

    measured: _Measured | None = None
    error: Exception | None = None
    try:
        llm = llm_factory(config.models)
        if config.mode == "single-shot":
            work = _single_shot(scenario, llm=llm, mcp=watch, seed=seed, trace=trace)
        else:
            work = _four_stage(scenario, config, llm=llm, mcp=watch, seed=seed, fork=fork,
                               trace=trace)
        measured = await asyncio.wait_for(work, timeout_s)
    except Exception as exc:
        error = exc

    if watch.failures:
        return failed("tool_transport", "; ".join(watch.failures))
    if error is not None:
        failure = _failure_class(error)
        return failed(failure, f"no result within {timeout_s} s" if failure == "timeout"
                      else f"{type(error).__name__}: {error}")
    assert measured is not None

    calls = _calls(trace)
    misconfigured = _misconfigured(calls, config.models)
    if misconfigured:
        return failed("harness_error", "model not as configured: "
                                       + "; ".join(sorted(set(misconfigured))))
    mismatched = _served_mismatch(calls)
    if mismatched:
        served = ", ".join(sorted({f"{c.requested_model} -> {c.model}" for c in mismatched}))
        return failed("served_model_mismatch", f"served model differs without a fallback: "
                                               f"{served}")
    row = ResultRow(
        key=key, block=block, tags=list(scenario.tags),
        status="truncated" if any(c.stop_reason == TRUNCATED_STOP for c in calls) else "ok",
        checks=measured.checks, exclusions=measured.exclusions, passed=passed(measured.checks),
        calls=calls, duration_ms=int((time.monotonic() - started) * 1000),
        tool_calls=sum(len(stage.tool_calls) for stage in trace.stages),
        tool_errors=dict(sorted(Counter(
            call.name for stage in trace.stages for call in stage.tool_calls
            if call.is_error).items())),
        fallback_used=any(c.fallback_used for c in calls),
        forked_from=(RunKey(scenario_id=scenario.id, config=config.fork_of, rep=rep)
                     if config.fork_of is not None else None),
        trace_file=None, reply=measured.reply, failure=measured.failure,
    )
    return outcome(row=row, measured=measured)
