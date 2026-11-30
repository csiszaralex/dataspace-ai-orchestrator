"""Block C: a phase of scenario runs, the pilot or one repetition, under
the budget of the cost ledger.

A phase is started only when the ledger can cover all of it (`estimate` plus the caller's
hold); then every run of the phase that has no result row yet is attempted once, each only when
the rest of the budget still covers it (`_PhaseRun._admit`). Each outcome
is stored as it completes, in this order: the ledger is charged for the run's calls, the trace
file is written, then the result row or the error row. The row comes last, so a key counts as
done only when its spend is already in the ledger and its trace on disk.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx
from orchestrator.agent import SINGLE_SHOT_TOOLS
from orchestrator.llm import StageModels
from orchestrator.models import READ_TOOLS, WRITE_TOOLS, LlmCall
from orchestrator.stages import LlmLike, McpLike
from pydantic import BaseModel

from evalkit.checks import RUN_COMPLETED, passed
from evalkit.configs import (
    CONFIGS,
    INITIAL_RUN_ESTIMATE_USD,
    PHASE_CONFIGS,
    VALIDATOR_TOOL,
    ConfigSpec,
)
from evalkit.end_state import END_STATE_KEYS, STUB_TIMEOUT_S, execute_and_read_back, stub_root
from evalkit.ledger import CostLedger
from evalkit.preflight import preflight
from evalkit.rows import ErrorRow, ResultRow, RunKey, RunStore
from evalkit.runner import FORK_SOURCES, ForkPoint, RunOutcome, fork_point_from_trace, run_one
from evalkit.scenarios import Scenario
from evalkit.seed_index import SeedIndex

# A run is budgeted at this multiple of the dearest measured run of its configuration.
ESTIMATE_FACTOR = 1.5
# The pilot: the first scenario with each of these tags, in every configuration.
PILOT_TAGS: tuple[str, ...] = ("happy", "invalid-sample")
# The configuration whose runs of repetition 1 get the end-state check.
END_STATE_CONFIG = "K1"
# The tools the block's runs call on the MCP server, refused in the preflight when one is
# missing: the read tools of the search stage (`orchestrator.models.READ_TOOLS`), the policy
# stage's validator, the single-shot agent's tools (`orchestrator.agent.SINGLE_SHOT_TOOLS`) and
# the write tools the end-state check executes (`orchestrator.models.WRITE_TOOLS`).
NEEDED_TOOLS: frozenset[str] = READ_TOOLS | {VALIDATOR_TOOL} | SINGLE_SHOT_TOOLS | WRITE_TOOLS
# The detail of the error row of a run cancelled before `run_one` returned.
CANCELLED_DETAIL = "cancelled before the run ended"
# The detail prefixes of the two kinds of error rows that are no failed attempt: an end-state
# check that raised (its K1 row is stored), and a dependent run without a fork point (never
# started).
END_STATE_ERROR_PREFIX = "end-state check:"
NO_FORK_PREFIX = "no fork point:"

ExtraChecks = Callable[[Scenario, ConfigSpec, RunOutcome], dict[str, bool | None]]


@dataclass(frozen=True)
class Phase:
    name: str
    scenario_ids: tuple[str, ...]
    configs: tuple[str, ...]
    rep: int
    end_state: bool   # K1 runs of this phase get the end-state check


@dataclass(frozen=True)
class PhaseReport:
    completed: int     # result rows written by this invocation
    errors: int        # error rows written by this invocation
    skipped: int       # runs of the phase that already had a result row
    spent_usd: float   # what this invocation added to the ledger
    refused: int = 0   # runs not started because the rest of the budget did not cover them


def phase_configs(configs: Sequence[str] | None = None) -> tuple[str, ...]:
    """The configurations of a phase: `PHASE_CONFIGS`, or the given names once each in the
    order of `CONFIGS`. A name that is not in `CONFIGS` raises ValueError, as does an empty
    selection. A dependent configuration may be named without its source: its fork point
    then comes from the stored source run (`_PhaseRun._stored_fork`)."""
    if configs is None:
        return PHASE_CONFIGS
    unknown = sorted(set(configs) - set(CONFIGS))
    if unknown:
        raise ValueError(f"unknown configurations {unknown}; known: {list(CONFIGS)}")
    if not configs:
        raise ValueError("no configuration selected")
    return tuple(name for name in CONFIGS if name in configs)


def pilot_phase(scenarios: Sequence[Scenario], configs: Sequence[str] | None = None) -> Phase:
    """The first scenario tagged "happy" and the first tagged "invalid-sample", in the
    configurations of `phase_configs`, as repetition 1: its rows are the first rows of
    repetition 1."""
    selected = phase_configs(configs)
    picked: list[str] = []
    for tag in PILOT_TAGS:
        match = next((s.id for s in scenarios if tag in s.tags), None)
        if match is None:
            raise ValueError(f"no scenario is tagged {tag!r}")
        picked.append(match)
    return Phase(name="pilot", scenario_ids=tuple(picked), configs=selected, rep=1,
                 end_state=True)


def rep_phase(scenarios: Sequence[Scenario], rep: int,
              configs: Sequence[str] | None = None) -> Phase:
    if rep < 1:
        raise ValueError(f"a repetition is numbered from 1, got {rep}")
    return Phase(name=f"rep{rep}", scenario_ids=tuple(s.id for s in scenarios),
                 configs=phase_configs(configs), rep=rep, end_state=rep == 1)


def phase_keys(phase: Phase) -> list[RunKey]:
    return [RunKey(scenario_id=s, config=c, rep=phase.rep)
            for s in phase.scenario_ids for c in phase.configs]


def run_label(key: RunKey) -> str:
    """The ledger label of the first attempt of one run; `CostLedger.max_observed` groups a
    configuration's runs by its `<config>:` prefix."""
    return f"{key.config}:{key.scenario_id}:rep{key.rep}"


def attempt_label(key: RunKey, used: set[str]) -> str:
    """The ledger label of the next attempt of `key`: `run_label`, then `<run_label>#2`,
    `#3`, ... for the labels already in `used` (`CostLedger.labels`). One label is one
    attempt, so a key that is run again (after an error row, or after its rows were
    discarded) never adds up with its earlier attempts in `CostLedger.max_observed`, which
    would inflate every later estimate of its configuration."""
    return next_attempt_label(run_label(key), used)


def next_attempt_label(base: str, used: set[str]) -> str:
    """`base`, or `<base>#2`, `#3`, ...: the first of them not in `used` (`attempt_label`)."""
    if base not in used:
        return base
    attempt = 2
    while f"{base}#{attempt}" in used:
        attempt += 1
    return f"{base}#{attempt}"


def no_fork_detail(source: str) -> str:
    return f"{NO_FORK_PREFIX} {source} failed"


def estimate(phase: Phase, ledger: CostLedger, done: set[RunKey], *,
             block: str = "scenarios") -> float:
    """For every run of the phase not in `done`: ESTIMATE_FACTOR times the dearest run of its
    configuration in `block` of the ledger, or times INITIAL_RUN_ESTIMATE_USD when none is
    recorded."""
    per_run: dict[str, float] = {}
    total = 0.0
    for key in phase_keys(phase):
        if key in done:
            continue
        if key.config not in per_run:
            per_run[key.config] = run_estimate(ledger, key.config, block=block)
        total += per_run[key.config]
    return total


def run_estimate(ledger: CostLedger, config: str, *, block: str = "scenarios") -> float:
    """The budget of one run of `config`: ESTIMATE_FACTOR times the dearest run of `config` in
    `block` of the ledger (`CostLedger.max_observed` over the measured entries only: a failed
    call booked at a worst-case estimate is no measured price), or times its
    INITIAL_RUN_ESTIMATE_USD when none is measured."""
    observed = ledger.max_observed(block, f"{config}:", measured_only=True)
    return ESTIMATE_FACTOR * (observed if observed is not None
                              else INITIAL_RUN_ESTIMATE_USD[config])


def _cancelled_call(stage: str, model: str) -> LlmCall:
    """A model call cancelled while awaiting its answer, so `LlmClient` never recorded it. It
    is booked as a failed call (the "exception:<name>" stop reason of
    `LlmClient._record_exception`), which `CostLedger.record_calls` charges an estimate."""
    return LlmCall(stage=stage, requested_model=model, model=model, input_tokens=0,
                   output_tokens=0, duration_ms=0, fallback_used=False,
                   stop_reason="exception:CancelledError")


class _CallTap:
    """What the ledger can still be charged with when a run is cancelled: a copy of every
    call the model client recorded, and one `_cancelled_call` per call cancelled in flight
    (by `run_one`'s timeout, by Ctrl-C, or by the crash of another run of the phase)."""

    def __init__(self) -> None:
        self.recorded: list[LlmCall] = []
        self.cancelled: list[LlmCall] = []

    def wrap(self, inner: LlmLike, models: StageModels) -> LlmLike:
        return _TappedLlm(inner, models, self)

    async def watch[R](self, stage: str, models: StageModels, calls: list[LlmCall],
                       call: Awaitable[R]) -> R:
        before = len(calls)
        try:
            return await call
        except asyncio.CancelledError:
            self.cancelled.append(_cancelled_call(stage, models.for_stage(stage)))
            raise
        finally:
            self.recorded.extend(calls[before:])


class _TappedLlm:
    """An LlmLike that passes every call to `inner` under `_CallTap.watch`."""

    def __init__(self, inner: LlmLike, models: StageModels, tap: _CallTap) -> None:
        self._inner, self._models, self._tap = inner, models, tap

    async def parse[T: BaseModel](self, stage: str, *, system: str,
                                  messages: list[dict[str, Any]], output_format: type[T],
                                  calls: list[LlmCall]) -> T:
        return await self._tap.watch(stage, self._models, calls, self._inner.parse(
            stage, system=system, messages=messages, output_format=output_format, calls=calls))

    async def create(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                     tools: list[dict[str, Any]], calls: list[LlmCall]) -> Any:
        return await self._tap.watch(stage, self._models, calls, self._inner.create(
            stage, system=system, messages=messages, tools=tools, calls=calls))


@dataclass(frozen=True)
class _Fork:
    """What a source run leaves its dependents: a fork point, or None with the detail of the
    dependent's error row; `refused` when the source was not started for the budget (then the
    dependent is refused too, without an error row)."""

    point: ForkPoint | None
    detail: str = ""
    refused: bool = False


@dataclass
class _PhaseRun:
    phase: Phase
    scenarios: dict[str, Scenario]
    store: RunStore
    ledger: CostLedger
    mcp: McpLike
    seed: SeedIndex
    llm_factory: Callable[[StageModels], LlmLike]
    stub_url: str
    transport: httpx.AsyncBaseTransport | None
    block: str
    extra_checks: ExtraChecks | None
    timeout_s: float
    semaphore: asyncio.Semaphore
    todo: set[RunKey]
    hold_usd: float
    completed: int = 0
    errors: int = 0
    refused: int = 0
    stopped: bool = False       # a run was refused for the budget: no further run starts
    reserved_usd: float = 0.0   # the per-run estimates of the runs in flight
    _sources: dict[tuple[str, str], _Fork] = field(default_factory=dict)
    _pending: dict[tuple[str, str], asyncio.Task[_Fork]] = field(default_factory=dict)

    def key(self, scenario: Scenario, config: str) -> RunKey:
        return RunKey(scenario_id=scenario.id, config=config, rep=self.phase.rep)

    async def run(self) -> None:
        scenarios = [self.scenarios[i] for i in self.phase.scenario_ids]
        sources = [c for c in self.phase.configs if CONFIGS[c].fork_of is None]
        dependents = [c for c in self.phase.configs if CONFIGS[c].fork_of is not None]
        if self.phase.end_state and END_STATE_CONFIG in sources:
            # The end-state check writes to the stub and resets it: its K1 runs and checks go
            # one after another, before any other run starts (ruling 6).
            for scenario in scenarios:
                self._sources[(scenario.id, END_STATE_CONFIG)] = await self._source(
                    scenario, END_STATE_CONFIG)
        async with asyncio.TaskGroup() as group:
            for scenario in scenarios:
                for config in sources:
                    if (scenario.id, config) not in self._sources:
                        self._pending[(scenario.id, config)] = group.create_task(
                            self._source(scenario, config))
            for scenario in scenarios:
                for config in dependents:
                    group.create_task(self._dependent(scenario, config))

    async def _source(self, scenario: Scenario, config: str) -> _Fork:
        """Run a configuration that forks from none (when its key is not done) and return the
        fork point it yields for its dependents."""
        key = self.key(scenario, config)
        if key not in self.todo:
            # Rebuilt only for a configuration another one forks from.
            return self._stored_fork(key) if config in FORK_SOURCES else _Fork(None)
        spec = CONFIGS[config]
        attempted = await self._attempt(scenario, spec, None)
        if attempted is None:
            return _Fork(None, refused=True)
        outcome, cost = attempted
        end_state, check_error = None, None
        if (self.phase.end_state and config == END_STATE_CONFIG and outcome.row is not None
                and outcome.staged is not None):
            end_state, check_error = await self._end_state(outcome)
        self._commit(scenario, spec, outcome, cost, end_state, check_error)
        if outcome.fork_point is not None:
            return _Fork(outcome.fork_point)
        return _Fork(None, no_fork_detail(config))

    async def _dependent(self, scenario: Scenario, config: str) -> None:
        key = self.key(scenario, config)
        if key not in self.todo:
            return
        spec = CONFIGS[config]
        source = spec.fork_of
        assert source is not None
        if (scenario.id, source) in self._sources:
            fork = self._sources[(scenario.id, source)]
        elif (scenario.id, source) in self._pending:
            fork = await self._pending[(scenario.id, source)]
        else:
            fork = self._stored_fork(self.key(scenario, source))
        if fork.refused:
            self.refused += 1
            return
        if fork.point is None:
            # One error row per key and detail: a later invocation does not repeat it.
            if not any(e.key == key and e.detail == fork.detail for e in self.store.errors()):
                self.store.append_error(ErrorRow(key=key, block=self.block,
                                                 failure_class="harness_error",
                                                 detail=fork.detail, calls=[]))
                self.errors += 1
            return
        attempted = await self._attempt(scenario, spec, fork.point)
        if attempted is not None:
            outcome, cost = attempted
            self._commit(scenario, spec, outcome, cost, None, None)

    def _stored_fork(self, key: RunKey) -> _Fork:
        """The fork point of a source run stored by an earlier invocation, from its trace."""
        row = next((r for r in self.store.rows() if r.key == key), None)
        if row is None:
            return _Fork(None, f"{NO_FORK_PREFIX} {key.config} has no result row")
        if row.checks.get(RUN_COMPLETED) is False:
            return _Fork(None, no_fork_detail(key.config))
        if row.trace_file is None:
            return _Fork(None, f"{NO_FORK_PREFIX} {key.config} has no trace file")
        try:
            trace = json.loads((self.store.directory / row.trace_file).read_text(
                encoding="utf-8"))
            return _Fork(fork_point_from_trace(trace))
        except (OSError, ValueError) as exc:
            return _Fork(None, f"{NO_FORK_PREFIX} {key.config} trace unreadable: {exc}")

    def _admit(self, config: str) -> float | None:
        """The budget reserved for one run of `config` when the rest of the budget covers it:
        `ledger.available() - hold_usd` must cover `run_estimate` of this run plus
        what the runs in flight have reserved. None when it does not: the run is refused, and
        from then on every run of the phase is (`stopped`)."""
        need = run_estimate(self.ledger, config, block=self.block)
        if self.stopped or self.ledger.available() - self.hold_usd < self.reserved_usd + need:
            self.stopped = True
            self.refused += 1
            return None
        self.reserved_usd += need
        return need

    async def _attempt(self, scenario: Scenario, spec: ConfigSpec,
                       fork: ForkPoint | None) -> tuple[RunOutcome, float] | None:
        """Run once if `_admit` lets the run start (None when it does not: nothing is written
        for the key). The ledger is charged for the run's calls in the same step as the run
        ends (no await in between), before anything else that could fail; an error outcome
        also books every call cancelled in flight (ruling 9). A run interrupted before
        `run_one` returns is charged what it recorded and the calls it had in flight, gets an
        error row (CANCELLED_DETAIL for a cancellation), and the interruption goes on: its key
        stays undone. The run's reservation is released once its ledger lines are written."""
        key = self.key(scenario, spec.name)
        tap = _CallTap()

        def factory(models: StageModels) -> LlmLike:
            return tap.wrap(self.llm_factory(models), models)

        async with self.semaphore:
            reserved = self._admit(spec.name)
            if reserved is None:
                return None
            label = attempt_label(key, self.ledger.labels(self.block))
            try:
                try:
                    outcome = await run_one(scenario, spec, self.phase.rep, mcp=self.mcp,
                                            seed=self.seed, llm_factory=factory, fork=fork,
                                            timeout_s=self.timeout_s, block=self.block)
                except BaseException as exc:
                    booked = tap.recorded + tap.cancelled
                    cost = self.ledger.record_calls(self.block, label, booked)
                    detail = (CANCELLED_DETAIL if isinstance(exc, asyncio.CancelledError)
                              else f"interrupted before the run ended: {type(exc).__name__}")
                    try:
                        self.store.append_error(ErrorRow(
                            key=key, block=self.block, failure_class="harness_error",
                            detail=detail, calls=booked, cost_usd=cost))
                        self.errors += 1
                    except Exception:  # noqa: BLE001, S110
                        # The interruption must go on as itself; the spend is already in
                        # the ledger, only this error row is lost.
                        pass
                    raise
                if outcome.row is not None:
                    calls = list(outcome.row.calls)
                else:
                    assert outcome.error is not None
                    calls = list(outcome.error.calls) + tap.cancelled
                return outcome, self.ledger.record_calls(self.block, label, calls)
            finally:
                self.reserved_usd -= reserved

    async def _end_state(self, outcome: RunOutcome
                         ) -> tuple[dict[str, bool | None], str | None]:
        assert outcome.staged is not None
        try:
            values = await execute_and_read_back(outcome.staged, mcp=self.mcp,
                                                 stub_url=self.stub_url,
                                                 transport=self.transport)
        except Exception as exc:
            return dict.fromkeys(END_STATE_KEYS, None), f"{type(exc).__name__}: {exc}"
        return values, None

    def _commit(self, scenario: Scenario, spec: ConfigSpec, outcome: RunOutcome, cost: float,
                end_state: dict[str, bool | None] | None, check_error: str | None) -> None:
        """Write the trace, then the row or the error (the ledger is already charged). The
        trace is serialised now, after the end-state check, so it holds the execute record."""
        if outcome.staged is not None:
            outcome.trace["stages"] = [s.model_dump(mode="json")
                                       for s in outcome.staged.trace.stages]
        if outcome.row is not None:
            checks = dict(outcome.row.checks)
            if self.extra_checks is not None:
                checks.update(self.extra_checks(scenario, spec, outcome))
            trace_file = self.store.write_trace(outcome.row.key, outcome.trace)
            row: ResultRow = outcome.row.model_copy(update={
                "checks": checks, "passed": passed(checks), "cost_usd": cost,
                "trace_file": trace_file, "end_state": end_state or {}})
            self.store.append(row)
            self.completed += 1
            if check_error is not None:
                self.store.append_error(ErrorRow(
                    key=row.key, block=self.block, failure_class="harness_error",
                    detail=f"{END_STATE_ERROR_PREFIX} {check_error}", calls=[]))
                self.errors += 1
            return
        assert outcome.error is not None
        self.store.write_trace(outcome.error.key, outcome.trace)
        self.store.append_error(outcome.error.model_copy(update={"cost_usd": cost}))
        self.errors += 1


async def run_phase(phase: Phase, *, scenarios: Sequence[Scenario], store: RunStore,
                    ledger: CostLedger, mcp: McpLike, seed: SeedIndex,
                    llm_factory: Callable[[StageModels], LlmLike], stub_url: str,
                    validator_url: str, block: str = "scenarios",
                    extra_checks: ExtraChecks | None = None, hold_usd: float = 0.0,
                    concurrency: int = 2, timeout_s: float = 600.0,
                    transport: httpx.AsyncBaseTransport | None = None,
                    seed_check: Callable[[McpLike], Awaitable[None]] | None = None,
                    ) -> PhaseReport:
    """Run every key of `phase` without a result row once, inside `ledger.paid_session()`.

    In order: `preflight`, then `seed_check` when given (it raises to refuse the phase, e.g.
    `evalkit.preflight.require_default_seed`); `ledger.require(estimate + hold_usd)` once for
    the whole phase, so it starts only when it can be finished; `POST /_reset` on the stub;
    then the runs. A phase
    with `end_state` first runs each scenario's K1 followed by its end-state check, one after
    the other, and then the rest with `concurrency`; otherwise everything runs with
    `concurrency`. A dependent run (K2) waits for its source run (K1) of the same scenario, or
    rebuilds the fork point from the source's stored trace when the source is already done;
    without a fork point it is an error row `harness_error` (`no_fork_detail`) and no run.
    `transport` replaces the HTTP transport of the preflight, the reset and the end-state check
    (tests). Before each run starts, `_PhaseRun._admit` checks that the rest of the budget
    still covers it; a refused run is not started and no run after it, while the runs in
    flight finish and are stored (`PhaseReport.refused`). A crash loses at most the runs in
    flight. The store is read under the lock; a phase with nothing left to run returns before
    the preflight."""
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least 1, got {concurrency}")
    if hold_usd < 0:
        raise ValueError(f"hold_usd must not be negative, got {hold_usd}")
    by_id = {s.id: s for s in scenarios}
    missing = [i for i in phase.scenario_ids if i not in by_id]
    if missing:
        raise ValueError(f"phase {phase.name}: unknown scenarios {missing}")
    keys = phase_keys(phase)
    with ledger.paid_session():
        # Read the store under the lock: another paid process may have finished runs since.
        store.reload()
        done = store.done()
        todo = {key for key in keys if key not in done}
        skipped = len(keys) - len(todo)
        if not todo:
            return PhaseReport(completed=0, errors=0, skipped=skipped, spent_usd=0.0)
        spent_before = ledger.spent()
        await preflight(mcp, validator_url=validator_url, stub_url=stub_url,
                        need=NEEDED_TOOLS, transport=transport)
        if seed_check is not None:
            await seed_check(mcp)
        needed = estimate(phase, ledger, done, block=block)
        ledger.require(needed + hold_usd,
                       f"{block} phase {phase.name}: {len(todo)} runs, estimate "
                       f"{needed:.4f} USD plus hold {hold_usd:.4f} USD")
        async with httpx.AsyncClient(transport=transport, timeout=STUB_TIMEOUT_S) as client:
            (await client.post(f"{stub_root(stub_url)}/_reset")).raise_for_status()
        work = _PhaseRun(phase=phase, scenarios=by_id, store=store, ledger=ledger, mcp=mcp,
                         seed=seed, llm_factory=llm_factory, stub_url=stub_url,
                         transport=transport, block=block, extra_checks=extra_checks,
                         timeout_s=timeout_s, semaphore=asyncio.Semaphore(concurrency),
                         todo=todo, hold_usd=hold_usd)
        await work.run()
        return PhaseReport(completed=work.completed, errors=work.errors, skipped=skipped,
                           spent_usd=ledger.spent() - spent_before, refused=work.refused)
