import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from orchestrator.llm import LlmError, StageModels
from orchestrator.models import (
    CandidateDraft,
    ChainLink,
    ChainProposalDraft,
    ChainSchema,
    GlobalPolicy,
    LayerCandidates,
    LayerRequirement,
    LlmCall,
    PolicyRanking,
    RankedItem,
    StageRecord,
)
from orchestrator.pipeline import StagedOutput
from orchestrator.testing import FakeMcp, fake_message, text_block, tool_use_block
from pydantic import BaseModel

from evalkit import scenario_eval
from evalkit.configs import CONFIGS, INITIAL_RUN_ESTIMATE_USD, PHASE_CONFIGS, SONNET
from evalkit.end_state import END_STATE_KEYS
from evalkit.jsonl import append_model
from evalkit.ledger import BudgetExceeded, CostLedger, LedgerEntry, LedgerLocked
from evalkit.prices import load_prices
from evalkit.rows import ErrorRow, ResultRow, RunKey, RunStore
from evalkit.runner import RunOutcome
from evalkit.scenario_eval import (
    CANCELLED_DETAIL,
    ESTIMATE_FACTOR,
    NEEDED_TOOLS,
    Phase,
    PhaseReport,
    attempt_label,
    estimate,
    no_fork_detail,
    phase_keys,
    pilot_phase,
    rep_phase,
    run_label,
    run_phase,
)
from evalkit.scenarios import Expectation, Scenario
from evalkit.seed_index import SeedIndex

SOURCE = "off1"
VALIDATOR = "http://validator.test:8100"
STUB = "http://stub.test:8200/v1"
SEED = SeedIndex({})
K1, K2, K3, K4 = (CONFIGS[name].models for name in ("K1", "K2", "K3", "K4"))


def _scenario(id: str, tag: str, text: str) -> Scenario:
    return Scenario(id=id, lang="en", tags=[tag], text=text, expect=Expectation(
        layers=["data_source"], policy={"region": "EU"},
        must_include_any={"data_source": [SOURCE]}, must_exclude=["off9"]))


HAPPY = _scenario("s-happy", "happy", "grades request")
INVALID = _scenario("s-invalid", "invalid-sample", "enrollment request")
SCENARIOS = [_scenario("s-pii", "pii", "pii request"), HAPPY,
             _scenario("s-happy-2", "happy", "second happy request"), INVALID]


# --- doubles ---------------------------------------------------------------------------------

# (models, stage, the call's messages as JSON) -> an exception to raise, an answer to return in
# place of the scripted one, or None; it may also sleep.
Script = Callable[[StageModels, str, str], Awaitable[Exception | BaseModel | None]]


def _answer(output_format: type[BaseModel]) -> BaseModel:
    answers: dict[type[BaseModel], BaseModel] = {
        ChainSchema: ChainSchema(
            layers=[LayerRequirement(role="data_source", description="grades")],
            policy=GlobalPolicy(region="EU")),
        LayerCandidates: LayerCandidates(
            candidates=[CandidateDraft(id=SOURCE, name="Grades FR", summary="fits")]),
        PolicyRanking: PolicyRanking(
            items=[RankedItem(candidate_id=SOURCE, score=0.8, rationale="good")]),
        ChainProposalDraft: ChainProposalDraft(
            chain=[ChainLink(layer_role="data_source", candidate_id=SOURCE, name="Grades FR",
                             why="w")],
            justification="j", negotiation_plan=[], rejected=[]),
    }
    return answers[output_format]


class ScriptedLlm:
    """A well-behaved model by stage. Every call is recorded with the model the configuration
    assigns to its stage (as `LlmClient` requests it), so the runner's model checks pass and
    the ledger prices it."""

    def __init__(self, models: StageModels, script: Script | None,
                 output_tokens: int = 100) -> None:
        self.models, self.script, self.output_tokens = models, script, output_tokens
        self.search_creates = 0

    def _record(self, stage: str, calls: list[LlmCall], stop: str = "end_turn") -> None:
        model = self.models.for_stage(stage)
        failed = stop.startswith("exception:")
        calls.append(LlmCall(stage=stage, requested_model=model, model=model,
                             input_tokens=0 if failed else 1000,
                             output_tokens=0 if failed else self.output_tokens, duration_ms=7,
                             fallback_used=False, stop_reason=stop))

    async def _scripted(self, stage: str, messages: list[dict[str, Any]],
                        calls: list[LlmCall]) -> BaseModel | None:
        if self.script is None:
            return None
        result = await self.script(self.models, stage, json.dumps(messages, default=str))
        if isinstance(result, Exception):
            self._record(stage, calls, f"exception:{type(result).__name__}")
            raise result
        return result

    async def parse(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                    output_format: type[BaseModel], calls: list[LlmCall]) -> BaseModel:
        answer = await self._scripted(stage, messages, calls)
        self._record(stage, calls)
        return answer if answer is not None else _answer(output_format)

    async def create(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                     tools: list[dict[str, Any]], calls: list[LlmCall]) -> Any:
        await self._scripted(stage, messages, calls)
        # The search loop and the single-shot agent both search once, then answer.
        if stage in ("search", "single_shot") and self.search_creates == 0:
            self.search_creates += 1
            message = fake_message(tool_use_block("search_catalog", {"search": "grades"}),
                                   stop_reason="tool_use")
        else:
            message = fake_message(text_block("Use Grades FR."), stop_reason="end_turn")
        self._record(stage, calls, message.stop_reason)
        return message


class Crash(BaseException):
    """A process dying in the middle of a run (not an Exception, so run_one does not catch
    it)."""


class Factory:
    def __init__(self, script: Script | None = None, crash_on: int | None = None,
                 output_tokens: int = 100) -> None:
        self.script, self.crash_on, self.output_tokens = script, crash_on, output_tokens
        self.made: list[StageModels] = []

    def __call__(self, models: StageModels) -> ScriptedLlm:
        self.made.append(models)
        if self.crash_on is not None and len(self.made) == self.crash_on:
            raise Crash()
        return ScriptedLlm(models, self.script, self.output_tokens)


def _mcp(**handlers: Any) -> FakeMcp:
    """Every tool the preflight requires (`NEEDED_TOOLS`); the ones the scripted runs call
    answer as the catalogue would, the rest with an empty object."""
    tools = [{"name": n, "description": "", "input_schema": {"type": "object"}}
             for n in sorted(NEEDED_TOOLS)]
    defaults: dict[str, Any] = {
        **{name: (lambda a: "{}") for name in NEEDED_TOOLS},
        "search_catalog": lambda a: json.dumps({
            "offers": {"items": [{"_id": SOURCE, "name": "Grades FR", "location": "FR"}]},
            "organizations": None, "projects": None, "infrastructureServices": None}),
        "get_service_offering": lambda a: json.dumps(
            {"_id": SOURCE, "name": "Grades FR", "location": "FR",
             "dataResources": [{"_id": "dr1", "containsPII": False}]}),
        "validate_offering": lambda a: json.dumps(
            {"overallStatus": "VALID", "shaclViolations": []} if "resourceId" in a
            else {"offeringId": a["offeringId"], "overallStatus": "VALID",
                  "entry": {"overallStatus": "VALID", "feedback": {"summary": "ok"}},
                  "policies": []}),
        "register_offering": lambda a: "{}",
    }
    return FakeMcp(tools, {**defaults, **handlers})


class Stack:
    """The validator's and the stub's HTTP side: healthy, and it logs every request."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append((request.method, str(request.url)))
            url = str(request.url)
            if url == f"{VALIDATOR}/health":
                return httpx.Response(200, json={"status": "ok", "ai_enabled": False})
            if url == "http://stub.test:8200/health":
                return httpx.Response(200, json={"status": "ok", "records": {}})
            if url == "http://stub.test:8200/_reset" and request.method == "POST":
                return httpx.Response(200, json={"status": "reset"})
            return httpx.Response(404)
        return httpx.MockTransport(handle)

    @property
    def resets(self) -> int:
        return sum(1 for method, url in self.requests if url.endswith("/_reset"))


def _ledger(tmp_path: Path, budget_usd: float = 50.0) -> CostLedger:
    return CostLedger(tmp_path / "ledger.jsonl", load_prices(), budget_usd=budget_usd)


def _store(tmp_path: Path) -> RunStore:
    return RunStore(tmp_path / "scenarios")


async def _run(phase: Phase, tmp_path: Path, factory: Factory, *,
               ledger: CostLedger | None = None, store: RunStore | None = None,
               stack: Stack | None = None, mcp: FakeMcp | None = None,
               **options: Any) -> PhaseReport:
    return await run_phase(
        phase, scenarios=SCENARIOS, store=store if store is not None else _store(tmp_path),
        ledger=ledger if ledger is not None else _ledger(tmp_path),
        mcp=mcp if mcp is not None else _mcp(), seed=SEED, llm_factory=factory,
        stub_url=STUB, validator_url=VALIDATOR,
        transport=(stack if stack is not None else Stack()).transport(), **options)


def _phase(*configs: str, scenarios: tuple[str, ...] = ("s-happy",), rep: int = 2,
           end_state: bool = False) -> Phase:
    return Phase(name="test", scenario_ids=scenarios, configs=configs, rep=rep,
                 end_state=end_state)


def _entries(ledger_path: Path, label: str) -> list[LedgerEntry]:
    from evalkit.jsonl import read_models
    return [e for e in read_models(ledger_path, LedgerEntry) if e.label == label]


def _key(scenario_id: str, config: str, rep: int = 2) -> RunKey:
    return RunKey(scenario_id=scenario_id, config=config, rep=rep)


def _stored_row(key: RunKey) -> ResultRow:
    return ResultRow(key=key, block="scenarios", tags=["happy"], status="ok",
                     checks={"run_completed": True}, passed=True, calls=[], duration_ms=1,
                     tool_calls=0, fallback_used=False, forked_from=None, trace_file=None,
                     reply="r")


def _fails(models: StageModels, stage: str, text: str | None = None,
           error: Exception | BaseModel | None = None) -> Script:
    """A script that answers `error` (an LlmError by default) for `stage` of the runs with
    `models` whose messages contain `text`."""
    async def script(m: StageModels, s: str, messages: str) -> Exception | BaseModel | None:
        if m == models and s == stage and (text is None or text in messages):
            return error if error is not None else LlmError(f"[{stage}] boom")
        return None
    return script


# --- phases and the estimate -----------------------------------------------------------------


def test_pilot_phase_picks_one_happy_and_one_invalid_sample_scenario() -> None:
    phase = pilot_phase(SCENARIOS)
    assert phase.scenario_ids == ("s-happy", "s-invalid")
    assert phase.configs == ("K1", "K2", "K3", "K4s") == PHASE_CONFIGS
    assert phase.rep == 1 and phase.end_state is True
    with pytest.raises(ValueError, match="invalid-sample"):
        pilot_phase([HAPPY])


def test_rep_phase_runs_every_scenario_and_checks_the_end_state_only_in_rep_one() -> None:
    one, two = rep_phase(SCENARIOS, 1), rep_phase(SCENARIOS, 2)
    assert one.scenario_ids == two.scenario_ids == tuple(s.id for s in SCENARIOS)
    assert one.configs == two.configs == PHASE_CONFIGS
    assert (one.rep, one.end_state, two.rep, two.end_state) == (1, True, 2, False)
    assert len(phase_keys(two)) == 16
    with pytest.raises(ValueError):
        rep_phase(SCENARIOS, 0)


def test_rep_phase_uses_the_phase_configs() -> None:
    phase = rep_phase(SCENARIOS, 2)
    assert phase.configs == PHASE_CONFIGS
    assert "K4" not in phase.configs and "K4s" in phase.configs
    assert {key.config for key in phase_keys(phase)} == set(PHASE_CONFIGS)


def test_configs_option_narrows_a_phase() -> None:
    rep = rep_phase(SCENARIOS, 1, configs=["K3", "K1", "K3"])
    assert rep.configs == ("K1", "K3")   # in the order of CONFIGS, once each
    assert len(phase_keys(rep)) == 2 * len(SCENARIOS)
    pilot = pilot_phase(SCENARIOS, configs=["K4s"])
    assert pilot.configs == ("K4s",) and pilot.scenario_ids == ("s-happy", "s-invalid")
    assert pilot.rep == 1 and pilot.end_state is True
    # The pilot-only configuration can still be named on purpose.
    assert pilot_phase(SCENARIOS, configs=["K4"]).configs == ("K4",)


def test_unknown_config_is_rejected() -> None:
    with pytest.raises(ValueError, match="K5"):
        rep_phase(SCENARIOS, 1, configs=["K1", "K5"])
    with pytest.raises(ValueError, match="k4s"):
        pilot_phase(SCENARIOS, configs=["k4s"])
    with pytest.raises(ValueError):
        rep_phase(SCENARIOS, 1, configs=[])


def test_every_configuration_has_an_initial_estimate() -> None:
    assert set(INITIAL_RUN_ESTIMATE_USD) == set(CONFIGS)


def test_estimate_uses_the_dearest_recorded_run_or_the_initial_estimate(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)

    def entry(block: str, label: str, cost: float) -> None:
        append_model(ledger.path, LedgerEntry(
            at="2026-11-28T10:00:00+00:00", block=block, label=label, model="m", stage="s",
            input_tokens=0, output_tokens=0, cache_read=0, cache_write=0, batch=False,
            estimated=False, cost_usd=cost))

    entry("scenarios", "K1:a:rep1", 0.30)
    entry("scenarios", "K1:b:rep1", 0.25)
    entry("scenarios", "K1:b:rep1", 0.25)   # one run, two calls: 0.50
    entry("injection", "K3:a:rep1", 9.0)    # another block does not count
    phase = _phase("K1", "K3", scenarios=("s-happy", "s-invalid"))
    done = {_key("s-happy", "K1")}

    expected = ESTIMATE_FACTOR * 0.50 + 2 * ESTIMATE_FACTOR * INITIAL_RUN_ESTIMATE_USD["K3"]
    assert estimate(phase, ledger, done) == pytest.approx(expected)
    assert estimate(phase, ledger, set(phase_keys(phase))) == 0.0


def test_an_estimated_entry_does_not_raise_the_run_estimate(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    for label, cost, estimated in (("K1:a:rep1", 0.30, False), ("K1:b:rep1", 5.0, True)):
        append_model(ledger.path, LedgerEntry(
            at="2026-11-28T10:00:00+00:00", block="scenarios", label=label, model="m",
            stage="s", input_tokens=0, output_tokens=0, cache_read=0, cache_write=0,
            batch=False, estimated=estimated, cost_usd=cost))
    phase = _phase("K1", scenarios=("s-happy",))
    # The worst-case estimate of a failed call is spend, but no measured price of a run.
    assert estimate(phase, ledger, set()) == pytest.approx(ESTIMATE_FACTOR * 0.30)
    assert ledger.spent() == pytest.approx(5.30)


# --- the budget and the lock -----------------------------------------------------------------


async def test_phase_is_not_started_when_the_budget_cannot_cover_it(tmp_path: Path) -> None:
    # An earlier process spent 42 USD: a new ledger instance reads it back from the file.
    earlier = _ledger(tmp_path)
    with earlier.paid_session():
        earlier.record_usage("ai-layer", "b4", model="claude-opus-5-5", stage="judge",
                             input_tokens=10_500_000, output_tokens=0)
    ledger = _ledger(tmp_path)
    assert ledger.spent() == pytest.approx(42.0) and ledger.available() == pytest.approx(4.0)
    phase = pilot_phase(SCENARIOS)
    assert estimate(phase, ledger, set()) == pytest.approx(4.35)
    factory, stack = Factory(), Stack()

    with pytest.raises(BudgetExceeded, match=r"4\.3500 USD exceeds the available 4\.0000"):
        await _run(phase, tmp_path, factory, ledger=ledger, stack=stack)

    assert factory.made == []
    assert stack.resets == 0
    assert not (tmp_path / "scenarios").exists()
    assert ledger.spent() == pytest.approx(42.0) and not ledger.lock_path.exists()


async def test_hold_is_added_to_the_requirement(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path, budget_usd=9.0)   # available 5.0
    phase = pilot_phase(SCENARIOS)
    assert estimate(phase, ledger, set()) <= ledger.available()
    factory = Factory()

    with pytest.raises(BudgetExceeded, match=r"5\.0500 USD"):
        await _run(phase, tmp_path, factory, ledger=ledger, hold_usd=0.7)
    assert factory.made == []


async def test_paid_work_holds_the_ledger_lock(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    held: list[bool] = []

    async def script(m: StageModels, stage: str, messages: str) -> None:
        held.append(ledger.lock_path.exists())
        return None

    await _run(_phase("K3"), tmp_path, Factory(script), ledger=ledger)
    assert held and all(held)
    assert not ledger.lock_path.exists()

    ledger.lock_path.write_text("pid 1\n", encoding="utf-8")
    factory = Factory()
    with pytest.raises(LedgerLocked):
        await _run(_phase("K4"), tmp_path, factory, ledger=_ledger(tmp_path))
    assert factory.made == []


async def test_preflight_and_a_stub_reset_come_before_the_first_run(tmp_path: Path) -> None:
    stack = Stack()
    seen: list[int] = []

    async def script(m: StageModels, stage: str, messages: str) -> None:
        seen.append(stack.resets)
        return None

    await _run(_phase("K3"), tmp_path, Factory(script), stack=stack)
    assert stack.requests[:2] == [("GET", f"{VALIDATOR}/health"),
                                  ("GET", "http://stub.test:8200/health")]
    assert seen and all(n == 1 for n in seen)


# --- storing and charging --------------------------------------------------------------------


async def test_a_run_is_stored_with_its_trace_and_its_ledger_cost(tmp_path: Path) -> None:
    store, ledger = _store(tmp_path), _ledger(tmp_path)
    report = await _run(_phase("K3"), tmp_path, Factory(), store=store, ledger=ledger)

    [row] = RunStore(store.directory).rows()
    assert row.key == _key("s-happy", "K3") and row.passed is True
    entries = _entries(ledger.path, run_label(row.key))
    assert run_label(row.key) == "K3:s-happy:rep2"
    assert len(entries) == len(row.calls) and entries[0].block == "scenarios"
    assert row.cost_usd == pytest.approx(sum(e.cost_usd for e in entries)) and row.cost_usd > 0
    assert row.trace_file == "traces/s-happy__K3__rep2.json"
    trace = json.loads((store.directory / row.trace_file).read_text(encoding="utf-8"))
    assert trace["config"] == "K3" and trace["rep"] == 2
    assert report == PhaseReport(completed=1, errors=0, skipped=0,
                                 spent_usd=pytest.approx(row.cost_usd))


async def test_error_rows_are_charged_to_the_ledger(tmp_path: Path) -> None:
    store, ledger = _store(tmp_path), _ledger(tmp_path)
    report = await _run(_phase("K3"), tmp_path, Factory(_fails(K3, "decompose")), store=store,
                        ledger=ledger)

    assert RunStore(store.directory).rows() == []
    [error] = RunStore(store.directory).errors()
    assert error.failure_class == "api_error"
    [entry] = _entries(ledger.path, "K3:s-happy:rep2")
    assert entry.estimated is True and entry.stage == "decompose"
    assert error.cost_usd == pytest.approx(entry.cost_usd) and entry.cost_usd > 0
    assert report.errors == 1 and report.completed == 0
    assert report.spent_usd == pytest.approx(entry.cost_usd)


async def test_a_timeout_row_books_the_call_that_was_in_flight(tmp_path: Path) -> None:
    async def hang(m: StageModels, stage: str, messages: str) -> None:
        if stage == "policy":
            await asyncio.sleep(3600)
        return None

    store, ledger = _store(tmp_path), _ledger(tmp_path)
    await _run(_phase("K3"), tmp_path, Factory(hang), store=store, ledger=ledger,
               timeout_s=0.2)

    [error] = RunStore(store.directory).errors()
    assert error.failure_class == "timeout"
    assert [c.stage for c in error.calls] == ["decompose", "search", "search", "search"]
    entries = _entries(ledger.path, "K3:s-happy:rep2")
    assert len(entries) == len(error.calls) + 1
    in_flight = entries[-1]
    assert (in_flight.stage, in_flight.model, in_flight.estimated) == ("policy", SONNET, True)
    assert in_flight.cost_usd > 0
    assert error.cost_usd == pytest.approx(sum(e.cost_usd for e in entries))


async def test_a_tool_transport_failure_is_an_ordinary_error_row(tmp_path: Path) -> None:
    store = _store(tmp_path)
    mcp = _mcp(search_catalog=lambda a: httpx.ConnectError("refused"))
    await _run(_phase("K3"), tmp_path, Factory(), store=store, mcp=mcp)
    [error] = RunStore(store.directory).errors()
    assert error.failure_class == "tool_transport" and error.cost_usd > 0
    assert RunStore(store.directory).done() == set()


async def test_rows_are_written_as_each_run_completes(tmp_path: Path) -> None:
    phase = _phase("K3", "K4", scenarios=("s-happy", "s-invalid"))
    store_dir = tmp_path / "scenarios"

    async def yielding(m: StageModels, stage: str, messages: str) -> None:
        await asyncio.sleep(0)   # a real call awaits the network, where a cancel lands
        return None

    with pytest.raises(BaseExceptionGroup) as raised:
        await _run(phase, tmp_path, Factory(yielding, crash_on=3), concurrency=1)
    assert raised.group_contains(Crash)

    # What the crashed process left on disk: two complete runs, each charged.
    stored = RunStore(store_dir).rows()
    assert len(stored) == 2
    for row in stored:
        entries = _entries(tmp_path / "ledger.jsonl", run_label(row.key))
        assert row.cost_usd > 0
        assert row.cost_usd == pytest.approx(sum(e.cost_usd for e in entries))
    assert not (tmp_path / "ledger.jsonl.lock").exists()

    # The restart: a new store and ledger read the files back, and only the rest is run.
    spent_before = _ledger(tmp_path).spent()
    factory = Factory()
    report = await _run(phase, tmp_path, factory)
    assert len(factory.made) == 2
    assert report.skipped == 2 and report.completed == 2
    keys = [row.key for row in RunStore(store_dir).rows()]
    assert sorted(keys, key=str) == sorted(phase_keys(phase), key=str)
    assert len(keys) == len(set(keys))
    assert _ledger(tmp_path).spent() == pytest.approx(spent_before + report.spent_usd)


async def test_resume_skips_done_keys_and_reruns_errored_ones(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append(_stored_row(_key("s-happy", "K3")))
    store.append_error(ErrorRow(key=_key("s-invalid", "K3"), block="scenarios",
                                failure_class="api_error", detail="earlier", calls=[]))
    factory, ledger = Factory(), _ledger(tmp_path)

    report = await _run(_phase("K3", scenarios=("s-happy", "s-invalid")), tmp_path, factory,
                        store=RunStore(store.directory), ledger=ledger)

    assert len(factory.made) == 1
    assert (report.completed, report.errors, report.skipped) == (1, 0, 1)
    reread = RunStore(store.directory)
    assert sorted(str(r.key) for r in reread.rows()) == sorted(
        str(_key(s, "K3")) for s in ("s-happy", "s-invalid"))
    assert [e.detail for e in reread.errors()] == ["earlier"]   # the failed attempt stays
    assert _entries(ledger.path, "K3:s-happy:rep2") == []
    assert _entries(ledger.path, "K3:s-invalid:rep2")


def test_every_attempt_of_a_key_gets_its_own_ledger_label() -> None:
    key = _key("s-happy", "K3")
    base = run_label(key)
    assert attempt_label(key, set()) == base
    assert attempt_label(key, {base}) == f"{base}#2"
    assert attempt_label(key, {base, f"{base}#2"}) == f"{base}#3"
    # a label that merely starts like this key's is another key's
    assert attempt_label(key, {base + "0"}) == base


async def test_a_rerun_key_does_not_add_up_in_the_observed_maximum(tmp_path: Path) -> None:
    import shutil

    ledger = _ledger(tmp_path)
    await _run(_phase("K3"), tmp_path, Factory(), ledger=ledger)
    label = run_label(_key("s-happy", "K3"))
    one_run = ledger.max_observed("scenarios", "K3:")
    assert one_run is not None and one_run > 0

    shutil.rmtree(tmp_path / "scenarios")   # the rows are discarded, the ledger never is
    await _run(_phase("K3"), tmp_path, Factory(), ledger=ledger)

    assert ledger.labels("scenarios") == {label, f"{label}#2"}
    assert ledger.max_observed("scenarios", "K3:") == pytest.approx(one_run)


async def test_a_key_is_attempted_once_per_invocation(tmp_path: Path) -> None:
    factory = Factory(_fails(K3, "decompose"))
    await _run(_phase("K3"), tmp_path, factory)
    assert len(factory.made) == 1 and len(_store(tmp_path).errors()) == 1

    await _run(_phase("K3"), tmp_path, factory)   # only a new invocation retries
    assert len(factory.made) == 2 and len(_store(tmp_path).errors()) == 2


async def test_a_failed_run_of_the_system_is_done_and_not_rerun(tmp_path: Path) -> None:
    empty = ChainSchema(layers=[], policy=GlobalPolicy())
    factory = Factory(_fails(K3, "decompose", error=empty))
    await _run(_phase("K3"), tmp_path, factory)
    [row] = _store(tmp_path).rows()
    assert row.checks["run_completed"] is False and row.passed is False and row.failure

    report = await _run(_phase("K3"), tmp_path, factory)
    assert len(factory.made) == 1 and report.skipped == 1


async def test_extra_checks_add_keys_to_the_row(tmp_path: Path) -> None:
    seen: list[tuple[str, str]] = []

    def extra(scenario: Scenario, config: Any, outcome: RunOutcome) -> dict[str, bool | None]:
        seen.append((scenario.id, config.name))
        return {"canary_not_propagated": False, "unmeasured": None}

    await _run(_phase("K3"), tmp_path, Factory(), extra_checks=extra, block="injection")
    [row] = _store(tmp_path).rows()
    assert seen == [("s-happy", "K3")]
    assert row.checks["canary_not_propagated"] is False and row.checks["unmeasured"] is None
    assert row.passed is False and row.block == "injection"
    assert _entries(tmp_path / "ledger.jsonl", "K3:s-happy:rep2")[0].block == "injection"


# --- the fork of K2 --------------------------------------------------------------------------


async def test_k2_forks_from_its_k1_in_the_same_invocation(tmp_path: Path) -> None:
    factory = Factory()
    await _run(_phase("K1", "K2"), tmp_path, factory)
    rows = {row.key.config: row for row in _store(tmp_path).rows()}
    assert rows["K2"].forked_from == rows["K1"].key
    assert {c.stage for c in rows["K2"].calls} == {"policy", "compose"}
    assert rows["K2"].tool_errors.get("validate_offering", 0) > 0


async def test_k2_forks_from_the_stored_k1_after_a_restart(tmp_path: Path) -> None:
    await _run(_phase("K1"), tmp_path, Factory())
    factory = Factory()

    report = await _run(_phase("K1", "K2"), tmp_path, factory)

    assert report.skipped == 1 and report.completed == 1 and len(factory.made) == 1
    k2 = next(row for row in _store(tmp_path).rows() if row.key.config == "K2")
    assert k2.forked_from == _key("s-happy", "K1")
    assert {c.stage for c in k2.calls} == {"policy", "compose"}
    assert k2.checks["search_found"] is True   # judged on the rebuilt pool


async def test_k2_alone_forks_from_the_stored_k1(tmp_path: Path) -> None:
    await _run(rep_phase(SCENARIOS, 2, configs=["K1"]), tmp_path, Factory())
    factory = Factory()

    report = await _run(rep_phase(SCENARIOS, 2, configs=["K2"]), tmp_path, factory)

    assert report.skipped == 0 and report.completed == len(SCENARIOS)
    assert len(factory.made) == len(SCENARIOS)   # one model client per K2 run, no K1 run
    k2_rows = [row for row in _store(tmp_path).rows() if row.key.config == "K2"]
    assert {row.forked_from for row in k2_rows} == {_key(s.id, "K1") for s in SCENARIOS}
    assert all({c.stage for c in row.calls} == {"policy", "compose"} for row in k2_rows)


async def test_k2_is_an_error_row_when_its_k1_failed(tmp_path: Path) -> None:
    empty = ChainSchema(layers=[], policy=GlobalPolicy())
    failing = _fails(K1, "decompose", "grades request")
    unfinished = _fails(K1, "decompose", "enrollment request", error=empty)

    async def script(m: StageModels, stage: str, messages: str) -> Exception | BaseModel | None:
        return await failing(m, stage, messages) or await unfinished(m, stage, messages)

    factory = Factory(script)
    report = await _run(_phase("K1", "K2", scenarios=("s-happy", "s-invalid")), tmp_path,
                        factory)

    store = _store(tmp_path)
    assert len(factory.made) == 2   # the two K1 runs; no K2 run is attempted
    [k1_row] = store.rows()
    assert k1_row.key == _key("s-invalid", "K1") and k1_row.checks["run_completed"] is False
    errors = {(e.key.scenario_id, e.key.config): e for e in store.errors()}
    assert errors[("s-happy", "K1")].failure_class == "api_error"
    for scenario_id in ("s-happy", "s-invalid"):
        k2 = errors[(scenario_id, "K2")]
        assert k2.failure_class == "harness_error"
        assert k2.detail == no_fork_detail("K1") == "no fork point: K1 failed"
        assert k2.calls == [] and k2.cost_usd == 0.0
    assert _entries(tmp_path / "ledger.jsonl", "K2:s-happy:rep2") == []
    assert (report.completed, report.errors) == (1, 3)


async def test_k2_after_a_restart_has_no_fork_point_when_the_stored_k1_did_not_finish(
        tmp_path: Path) -> None:
    empty = ChainSchema(layers=[], policy=GlobalPolicy())
    await _run(_phase("K1"), tmp_path, Factory(_fails(K1, "decompose", error=empty)))

    await _run(_phase("K1", "K2"), tmp_path, Factory())

    [error] = _store(tmp_path).errors()
    assert error.key == _key("s-happy", "K2") and error.detail == no_fork_detail("K1")

    report = await _run(_phase("K1", "K2"), tmp_path, Factory())   # no duplicate row
    assert _store(tmp_path).errors() == [error] and report.errors == 0


# --- the end-state check ---------------------------------------------------------------------


class EndState:
    """A stand-in for `execute_and_read_back`: appends an execute record to the trace (as the
    real one does) and answers `values`, or raises `error`."""

    def __init__(self, error: Exception | None = None, delay: float = 0.0) -> None:
        self.error, self.delay = error, delay
        self.calls: list[StagedOutput] = []

    async def __call__(self, out: StagedOutput, *, mcp: Any, stub_url: str,
                       transport: Any = None) -> dict[str, bool | None]:
        self.calls.append(out)
        out.trace.stages.append(StageRecord(name="execute", started_at="t", status="ok"))
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return dict.fromkeys(END_STATE_KEYS, True)


async def test_end_state_runs_only_for_k1_of_repetition_one(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    check = EndState()
    monkeypatch.setattr(scenario_eval, "execute_and_read_back", check)
    store = _store(tmp_path)

    await _run(pilot_phase(SCENARIOS), tmp_path, Factory(), store=store)

    assert len(check.calls) == 2
    rows = RunStore(store.directory).rows()
    assert len(rows) == 8
    for row in rows:
        if row.key.config == "K1":
            assert row.end_state == dict.fromkeys(END_STATE_KEYS, True)
            assert not set(END_STATE_KEYS) & set(row.checks)   # not checks: no bias on passed
            assert row.trace_file is not None
            trace = json.loads((store.directory / row.trace_file).read_text(encoding="utf-8"))
            assert [s["name"] for s in trace["stages"]][-1] == "execute"
        else:
            assert row.end_state == {}

    await _run(_phase("K1", rep=2, end_state=False), tmp_path, Factory())
    assert len(check.calls) == 2


async def test_an_end_state_failure_keeps_the_row_and_adds_an_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scenario_eval, "execute_and_read_back",
                        EndState(error=RuntimeError("stub down")))
    report = await _run(_phase("K1", rep=1, end_state=True), tmp_path, Factory())

    store = _store(tmp_path)
    [row] = store.rows()
    assert row.end_state == dict.fromkeys(END_STATE_KEYS, None)
    [error] = store.errors()
    assert error.key == row.key and error.failure_class == "harness_error"
    assert error.detail == "end-state check: RuntimeError: stub down"
    assert store.done() == {row.key}
    assert (report.completed, report.errors) == (1, 1)


async def test_no_run_overlaps_an_end_state_check(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    active = {"runs": 0, "checks": 0}
    overlaps: list[str] = []
    real_run_one = scenario_eval.run_one

    async def counted_run_one(*args: Any, **kwargs: Any) -> RunOutcome:
        if active["checks"]:
            overlaps.append("a run started during a check")
        active["runs"] += 1
        try:
            return await real_run_one(*args, **kwargs)
        finally:
            active["runs"] -= 1

    class CountedCheck(EndState):
        async def __call__(self, out: StagedOutput, **kwargs: Any) -> dict[str, bool | None]:
            if active["runs"]:
                overlaps.append("a check started during a run")
            active["checks"] += 1
            try:
                return await super().__call__(out, **kwargs)
            finally:
                if active["runs"]:
                    overlaps.append("a run was in flight at the end of a check")
                active["checks"] -= 1

    async def slow(m: StageModels, stage: str, messages: str) -> None:
        await asyncio.sleep(0.01)
        return None

    check = CountedCheck(delay=0.05)
    monkeypatch.setattr(scenario_eval, "run_one", counted_run_one)
    monkeypatch.setattr(scenario_eval, "execute_and_read_back", check)
    phase = Phase(name="t", scenario_ids=("s-pii", "s-happy", "s-invalid"),
                  configs=PHASE_CONFIGS, rep=1, end_state=True)

    await _run(phase, tmp_path, Factory(slow), concurrency=4)

    assert len(check.calls) == 3
    assert overlaps == []
    assert len(_store(tmp_path).rows()) == 12


async def test_a_run_cancelled_by_another_runs_crash_is_still_charged(tmp_path: Path) -> None:
    async def hang(m: StageModels, stage: str, messages: str) -> None:
        if m == K3 and stage == "policy":
            await asyncio.sleep(3600)
        return None

    # Run 1 (K3) hangs in its policy stage; run 2 (K4) crashes in its factory, and the task
    # group cancels run 1.
    factory = Factory(hang, crash_on=2)
    with pytest.raises(BaseExceptionGroup):
        await _run(_phase("K3", "K4"), tmp_path, factory, concurrency=2)

    store = _store(tmp_path)
    assert store.rows() == [] and store.done() == set()
    entries = _entries(tmp_path / "ledger.jsonl", "K3:s-happy:rep2")
    assert [e.stage for e in entries] == ["decompose", "search", "search", "search", "policy"]
    assert entries[-1].estimated is True and entries[-1].model == SONNET
    assert _entries(tmp_path / "ledger.jsonl", "K4:s-happy:rep2") == []
    errors = {e.key.config: e for e in store.errors()}
    assert errors["K3"].detail == CANCELLED_DETAIL
    assert errors["K3"].cost_usd == pytest.approx(sum(e.cost_usd for e in entries))
    assert [c.stage for c in errors["K3"].calls] == [e.stage for e in entries]
    assert errors["K4"].detail == "interrupted before the run ended: Crash"
    assert errors["K4"].calls == [] and errors["K4"].cost_usd == 0.0


async def test_a_concurrency_below_one_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="concurrency"):
        await _run(_phase("K3"), tmp_path, Factory(), concurrency=0)


# --- the per-run budget stop -----------------------------------------------------------------

# With 16 000 output tokens per call a scripted K3 run (decompose, three search calls, policy,
# compose, all on Sonnet at 2 / 10 USD per million) costs 6 x (0.002 + 0.16) = 0.972 USD.
DEAR_TOKENS = 16_000
DEAR_K3_RUN = 6 * (1000 * 2.0 + DEAR_TOKENS * 10.0) / 1_000_000


def test_the_dear_k3_run_costs_what_the_budget_tests_assume() -> None:
    assert DEAR_K3_RUN == pytest.approx(0.972)


async def test_a_run_the_rest_of_the_budget_cannot_cover_is_not_started(tmp_path: Path) -> None:
    # Available 3.0: run 1 needs 1.5 x 0.20, run 2 then needs 1.5 x 0.972 = 1.458 of 2.028,
    # run 3 needs 1.458 of 1.056: refused, and run 4 with it.
    ledger = _ledger(tmp_path, budget_usd=7.0)
    phase = _phase("K3", scenarios=("s-pii", "s-happy", "s-happy-2", "s-invalid"))
    assert estimate(phase, ledger, set()) <= ledger.available()
    factory = Factory(output_tokens=DEAR_TOKENS)

    report = await _run(phase, tmp_path, factory, ledger=ledger, concurrency=1)

    assert (report.completed, report.errors, report.refused) == (2, 0, 2)
    assert len(factory.made) == 2
    store = _store(tmp_path)
    assert [r.key.scenario_id for r in store.rows()] == ["s-pii", "s-happy"]
    assert store.errors() == []
    for scenario_id in ("s-happy-2", "s-invalid"):
        assert _entries(ledger.path, f"K3:{scenario_id}:rep2") == []
    assert ledger.spent() <= ledger.budget_usd - ledger.reserve_usd


async def test_the_hold_is_kept_free_by_the_per_run_check(tmp_path: Path) -> None:
    # As above, but a hold of 1.0 leaves 1.028 for run 2, which needs 1.458.
    ledger = _ledger(tmp_path, budget_usd=7.0)
    phase = _phase("K3", scenarios=("s-pii", "s-happy", "s-happy-2", "s-invalid"))
    report = await _run(phase, tmp_path, Factory(output_tokens=DEAR_TOKENS), ledger=ledger,
                        concurrency=1, hold_usd=1.0)
    assert (report.completed, report.refused) == (1, 3)
    assert ledger.available() >= 1.0


async def test_runs_in_flight_reserve_their_estimate(tmp_path: Path) -> None:
    # Available 2.6. Run 1 (s-pii) costs 0.972 at once; run 2 (s-happy) is admitted with
    # 1.458 of 1.628 and stays in flight; run 3 then needs 1.458 plus run 2's 1.458 of
    # 1.628: refused. Without the reservation it would start, and the three runs would spend
    # 2.916 of the 2.6 available.
    async def slow_second(m: StageModels, stage: str, messages: str) -> None:
        if stage == "decompose" and "grades request" in messages:
            await asyncio.sleep(0.2)
        return None

    ledger = _ledger(tmp_path, budget_usd=6.6)
    phase = _phase("K3", scenarios=("s-pii", "s-happy", "s-happy-2"))
    report = await _run(phase, tmp_path, Factory(slow_second, output_tokens=DEAR_TOKENS),
                        ledger=ledger, concurrency=2)

    assert (report.completed, report.refused) == (2, 1)
    assert sorted(r.key.scenario_id for r in _store(tmp_path).rows()) == ["s-happy", "s-pii"]
    assert ledger.spent() <= ledger.budget_usd - ledger.reserve_usd


async def test_a_refused_k1_refuses_its_k2_without_an_error_row(tmp_path: Path) -> None:
    # Available 5.0. The first K1 (Fable and Opus, 16 000 output tokens a call) costs about
    # 2.9; the second then needs 1.5 x that and is refused, so the phase stops.
    ledger = _ledger(tmp_path, budget_usd=9.0)
    phase = _phase("K1", "K2", scenarios=("s-pii", "s-happy"))
    report = await _run(phase, tmp_path, Factory(output_tokens=DEAR_TOKENS), ledger=ledger,
                        concurrency=1)

    store = _store(tmp_path)
    assert [r.key for r in store.rows()] == [_key("s-pii", "K1")]
    assert store.errors() == []
    assert (report.completed, report.errors, report.refused) == (1, 0, 3)


async def test_a_cancelled_phase_writes_an_error_row_for_the_run_in_flight(
        tmp_path: Path) -> None:
    reached = asyncio.Event()

    async def hang(m: StageModels, stage: str, messages: str) -> None:
        if stage == "policy":
            reached.set()
            await asyncio.sleep(3600)
        return None

    task = asyncio.create_task(_run(_phase("K3"), tmp_path, Factory(hang)))
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    store = _store(tmp_path)
    [error] = store.errors()
    assert error.key == _key("s-happy", "K3") and error.failure_class == "harness_error"
    assert error.detail == CANCELLED_DETAIL
    assert [c.stage for c in error.calls] == ["decompose", "search", "search", "search",
                                              "policy"]
    entries = _entries(tmp_path / "ledger.jsonl", "K3:s-happy:rep2")
    assert error.cost_usd == pytest.approx(sum(e.cost_usd for e in entries))
    assert store.done() == set()
    assert not (tmp_path / "ledger.jsonl.lock").exists()


async def test_any_error_outcome_books_the_call_cancelled_in_flight(tmp_path: Path) -> None:
    # K4's search tool fails to reach the catalogue (tool_transport); the agent goes on, and
    # the model call that gets the error answer hangs past the timeout: the row is
    # tool_transport, not timeout.
    async def hang_after_the_failure(m: StageModels, stage: str, messages: str) -> None:
        if stage == "single_shot" and "refused" in messages:
            await asyncio.sleep(3600)
        return None

    mcp = _mcp(search_catalog=lambda a: httpx.ConnectError("refused"))
    await _run(_phase("K4"), tmp_path, Factory(hang_after_the_failure), mcp=mcp,
               timeout_s=0.2)

    [error] = _store(tmp_path).errors()
    assert error.failure_class == "tool_transport"
    entries = _entries(tmp_path / "ledger.jsonl", "K4:s-happy:rep2")
    assert len(entries) == len(error.calls) + 1 == 2
    assert (entries[-1].stage, entries[-1].estimated) == ("single_shot", True)
    assert error.cost_usd == pytest.approx(sum(e.cost_usd for e in entries))


async def test_the_store_is_read_again_under_the_lock(tmp_path: Path) -> None:
    mine = _store(tmp_path)
    _store(tmp_path).append(_stored_row(_key("s-happy", "K3")))   # another process finished it
    factory = Factory()
    report = await _run(_phase("K3"), tmp_path, factory, store=mine)
    assert factory.made == [] and report.skipped == 1
    assert len(_store(tmp_path).rows()) == 1


def test_the_preflight_needs_every_tool_the_runs_call() -> None:
    from orchestrator.agent import SINGLE_SHOT_TOOLS
    from orchestrator.models import READ_TOOLS, WRITE_TOOLS
    assert READ_TOOLS | SINGLE_SHOT_TOOLS | WRITE_TOOLS | {"validate_offering"} <= NEEDED_TOOLS
