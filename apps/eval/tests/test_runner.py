import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import httpx
import pytest
from orchestrator import agent
from orchestrator.llm import LlmError, LlmRefusal, StageModels
from orchestrator.mcp_client import ToolError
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
)
from orchestrator.pipeline import run_pipeline
from orchestrator.testing import FakeLlm, FakeMcp, fake_message, text_block, tool_use_block
from pydantic import BaseModel

from evalkit import ledger
from evalkit.checks import failed_run_checks
from evalkit.configs import CONFIGS, ConfigSpec
from evalkit.rows import RunKey, RunStore
from evalkit.runner import ForkPoint, RunOutcome, fork_point_from_trace, run_one
from evalkit.scenarios import Expectation, Scenario
from evalkit.seed_index import SeedIndex

T = TypeVar("T", bound=BaseModel)

SOURCE = "off1"
TOOLS = [{"name": n, "description": "", "input_schema": {"type": "object"}}
         for n in ("search_catalog", "validate_offering", "get_service_offering")]
SEARCH_RESULT = json.dumps({
    "offers": {"items": [{"_id": SOURCE, "name": "Grades FR", "location": "FR"}]},
    "organizations": None, "projects": None, "infrastructureServices": None,
})
SCENARIO = Scenario(
    id="s1", lang="en", tags=["happy"], text="EU grades",
    expect=Expectation(layers=["data_source"], policy={"region": "EU"},
                       must_include_any={"data_source": [SOURCE]}, must_exclude=["off9"]),
)
SEED = SeedIndex({})
K1, K2, K3, K4 = (CONFIGS[name] for name in ("K1", "K2", "K3", "K4"))


def _schema() -> ChainSchema:
    return ChainSchema(layers=[LayerRequirement(role="data_source", description="grades")],
                       policy=GlobalPolicy(region="EU"))


def _policy_and_compose() -> list[Any]:
    return [
        PolicyRanking(items=[RankedItem(candidate_id=SOURCE, score=0.8, rationale="good")]),
        ChainProposalDraft(
            chain=[ChainLink(layer_role="data_source", candidate_id=SOURCE, name="Grades FR",
                             why="w")],
            justification="j", negotiation_plan=[], rejected=[],
        ),
    ]


def _four_stage_llm(llm: FakeLlm | None = None) -> FakeLlm:
    llm = llm if llm is not None else FakeLlm()
    llm.parse_queue += [
        _schema(),
        LayerCandidates(candidates=[CandidateDraft(id=SOURCE, name="Grades FR", summary="fits")]),
        *_policy_and_compose(),
    ]
    llm.create_queue += [
        fake_message(tool_use_block("search_catalog", {"search": "grades"}),
                     stop_reason="tool_use"),
        fake_message(text_block("found"), stop_reason="end_turn"),
    ]
    return llm


def _fork_llm() -> FakeLlm:
    llm = FakeLlm()
    llm.parse_queue += _policy_and_compose()
    return llm


def _mcp() -> FakeMcp:
    return FakeMcp(TOOLS, {
        "search_catalog": lambda a: SEARCH_RESULT,
        "get_service_offering": lambda a: json.dumps(
            {"_id": SOURCE, "name": "Grades FR", "location": "FR",
             "dataResources": [{"_id": "dr1", "containsPII": False}]}),
        "validate_offering": lambda a: json.dumps(
            {"overallStatus": "VALID", "shaclViolations": []} if "resourceId" in a
            else {"offeringId": a["offeringId"], "overallStatus": "VALID",
                  "entry": {"overallStatus": "VALID", "feedback": {"summary": "ok"}},
                  "policies": []}),
    })


Served = Callable[[str], dict[str, Any]]


class _Configured:
    """The LlmClient's recording as the configuration asks: FakeLlm records the model 'fake',
    so every call is rewritten to the model `models` assigns to its stage (as
    `LlmClient._common_kwargs` requests it), then with `served(requested)` on top."""

    def __init__(self, inner: Any, models: StageModels, served: Served | None) -> None:
        self._inner, self._models, self._served = inner, models, served

    def _rewrite(self, stage: str, calls: list[LlmCall]) -> None:
        requested = self._models.for_stage(stage)
        update: dict[str, Any] = {"requested_model": requested, "model": requested}
        if self._served is not None:
            update.update(self._served(requested))
        calls[-1] = calls[-1].model_copy(update=update)

    async def parse(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                    output_format: type[T], calls: list[LlmCall]) -> T:
        result: T = await self._inner.parse(stage, system=system, messages=messages,
                                            output_format=output_format, calls=calls)
        self._rewrite(stage, calls)
        return result

    async def create(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                     tools: list[dict[str, Any]], calls: list[LlmCall]) -> Any:
        result = await self._inner.create(stage, system=system, messages=messages, tools=tools,
                                          calls=calls)
        self._rewrite(stage, calls)
        return result


def _factory(llm: Any, seen: list[StageModels] | None = None, served: Served | None = None,
             ) -> Callable[[StageModels], Any]:
    def make(models: StageModels) -> Any:
        if seen is not None:
            seen.append(models)
        return _Configured(llm, models, served)
    return make


async def _run(config: ConfigSpec, llm: Any, mcp: Any = None, *,
               fork: ForkPoint | None = None, timeout_s: float = 600.0,
               served: Served | None = None) -> RunOutcome:
    return await run_one(SCENARIO, config, 1, mcp=mcp if mcp is not None else _mcp(), seed=SEED,
                         llm_factory=_factory(llm, served=served), fork=fork,
                         timeout_s=timeout_s)


def _calls_of(mcp: FakeMcp, name: str) -> int:
    return sum(1 for called, _ in mcp.calls if called == name)


# --- four-stage runs -------------------------------------------------------------------------


async def test_k1_success_gives_a_checked_row_a_fork_point_and_the_staged_output() -> None:
    seen: list[StageModels] = []
    out = await run_one(SCENARIO, K1, 2, mcp=_mcp(), seed=SEED,
                        llm_factory=_factory(_four_stage_llm(), seen))

    assert out.error is None and out.row is not None and out.staged is not None
    row = out.row
    assert seen == [K1.models]
    assert row.key == RunKey(scenario_id="s1", config="K1", rep=2)
    assert row.block == "scenarios" and row.tags == ["happy"] and row.status == "ok"
    assert row.checks["decompose_layers"] is True and row.checks["search_found"] is True
    assert row.checks["chain_complete"] is True and row.passed is True
    assert row.exclusions == {"off9": "never_found"}
    # search_catalog; get_service_offering; validate_offering for the entry and for dr1
    assert len(row.calls) == 6 and row.tool_calls == 4
    assert row.fallback_used is False and row.forked_from is None and row.trace_file is None
    assert "Grades FR" in row.reply
    assert out.fork_point is not None and out.fork_point.schema == out.staged.schema
    assert out.fork_point.pool_json["by_layer"]["data_source"][0]["id"] == SOURCE
    assert out.trace["scenario_id"] == "s1" and out.trace["config"] == "K1"
    assert out.trace["rep"] == 2
    assert [s["name"] for s in out.trace["stages"]] == ["decompose", "search", "policy",
                                                         "compose"]


async def test_k1_agrees_with_run_pipeline() -> None:
    out = await _run(K1, _four_stage_llm())
    response = await run_pipeline("EU grades", llm=_four_stage_llm(), mcp=_mcp())

    assert out.staged is not None and out.row is not None
    assert out.staged.proposal == response.proposal
    assert [s.name for s in out.staged.trace.stages] == [s.name for s in response.trace.stages]
    assert out.row.reply == response.reply


async def test_block_is_passed_through() -> None:
    out = await run_one(SCENARIO, K1, 1, mcp=_mcp(), seed=SEED,
                        llm_factory=_factory(_four_stage_llm()), block="injection")
    assert out.row is not None and out.row.block == "injection"


async def test_k3_runs_all_four_stages_with_its_own_models() -> None:
    seen: list[StageModels] = []
    out = await run_one(SCENARIO, K3, 1, mcp=_mcp(), seed=SEED,
                        llm_factory=_factory(_four_stage_llm(), seen))
    assert seen == [K3.models]
    assert out.row is not None and out.staged is not None
    assert [s.name for s in out.staged.trace.stages] == ["decompose", "search", "policy",
                                                         "compose"]
    assert out.fork_point is None


async def test_k2_requires_a_fork_point() -> None:
    llm = _fork_llm()
    out = await _run(K2, llm)
    assert out.row is None and out.error is not None
    assert out.error.failure_class == "harness_error" and "fork" in out.error.detail
    assert llm.parse_calls == [] and llm.create_calls == []


async def test_k2_makes_no_decompose_or_search_call() -> None:
    k1 = await _run(K1, _four_stage_llm())
    assert k1.fork_point is not None
    llm, mcp = _fork_llm(), _mcp()

    out = await _run(K2, llm, mcp, fork=k1.fork_point)

    assert out.row is not None and out.staged is not None
    assert {c["stage"] for c in llm.parse_calls + llm.create_calls} == {"policy", "compose"}
    assert [s.name for s in out.staged.trace.stages] == ["policy", "compose"]
    assert _calls_of(mcp, "search_catalog") == 0
    # The validator is off: no validate_offering call reaches the MCP server, and the policy
    # stage records the refused calls as errors.
    assert _calls_of(mcp, "validate_offering") == 0
    refused = [t for t in out.staged.trace.stages[0].tool_calls if t.name == "validate_offering"]
    assert refused and all(t.is_error for t in refused)
    assert out.row.tool_errors == {"validate_offering": len(refused)}
    assert k1.row is not None and k1.row.tool_errors == {}
    assert out.row.forked_from == RunKey(scenario_id="s1", config="K1", rep=1)
    assert out.row.checks["search_found"] is True   # judged on the fork point's pool
    assert out.fork_point is None


async def test_k2_rebuilds_the_pool_so_it_hydrates_on_its_own() -> None:
    k1_mcp = _mcp()
    k1 = await _run(K1, _four_stage_llm(), k1_mcp)
    assert k1.fork_point is not None
    pool_before = json.loads(json.dumps(k1.fork_point.pool_json))
    assert _calls_of(k1_mcp, "get_service_offering") == 1

    # Two forks from the same point: each must hydrate the candidate itself, so neither may
    # see a pool object another run has extended in place.
    for _ in range(2):
        k2_mcp = _mcp()
        out = await _run(K2, _fork_llm(), k2_mcp, fork=k1.fork_point)
        assert out.row is not None
        assert _calls_of(k2_mcp, "get_service_offering") == 1
    assert k1.fork_point.pool_json == pool_before


async def test_pipeline_stage_failure_without_a_model_error_is_a_harness_error() -> None:
    llm = _four_stage_llm()
    llm.parse_queue[-1] = ValueError("compose blew up")
    out = await _run(K1, llm)
    assert out.error is not None and out.error.failure_class == "harness_error"
    assert "compose blew up" in out.error.detail and len(out.error.calls) == 6
    assert out.row is None and out.staged is None and out.fork_point is None


async def test_stage_error_is_a_failed_result_row_not_an_error() -> None:
    llm = _four_stage_llm()
    llm.parse_queue[-1] = ChainProposalDraft(
        chain=[ChainLink(layer_role="data_source", candidate_id="off9", name="Excluded",
                         why="w")],
        justification="j", negotiation_plan=[], rejected=[])
    out = await _run(K1, llm)

    assert out.error is None and out.row is not None
    row = out.row
    assert row.passed is False and row.checks == failed_run_checks()
    assert row.failure is not None and row.failure.startswith("compose: StageError")
    assert "off9" in row.failure and row.reply.startswith("[error] compose")
    assert len(row.calls) == 6 and row.exclusions == {}
    assert out.staged is None and out.fork_point is None
    assert [s["name"] for s in out.trace["stages"]][-1] == "compose"


async def test_api_error_inside_a_stage_stays_an_error_row() -> None:
    llm = _four_stage_llm()
    llm.parse_queue[2] = LlmError("[policy] overloaded")
    out = await _run(K1, llm)
    assert out.row is None and out.error is not None
    assert out.error.failure_class == "api_error" and "overloaded" in out.error.detail
    assert [c.stage for c in out.error.calls] == ["decompose", "search", "search", "search",
                                                  "policy"]
    assert out.error.key == RunKey(scenario_id="s1", config="K1", rep=1)
    assert out.fork_point is None and out.staged is None


async def test_timeout_becomes_an_error_row_with_the_calls_so_far() -> None:
    llm = _four_stage_llm()
    parse = llm.parse

    async def hanging_parse(stage: str, **kwargs: Any) -> Any:
        if stage == "policy":
            await asyncio.sleep(3600)
        return await parse(stage, **kwargs)

    llm.parse = hanging_parse  # type: ignore[method-assign]
    out = await _run(K1, llm, timeout_s=0.05)

    assert out.row is None and out.error is not None
    assert out.error.failure_class == "timeout"
    assert [c.stage for c in out.error.calls] == ["decompose", "search", "search", "search"]
    assert [s["name"] for s in out.trace["stages"]] == ["decompose", "search", "policy"]


async def test_refusal_becomes_an_error_row() -> None:
    llm = _four_stage_llm()
    llm.parse_queue[0] = LlmRefusal("[decompose] model refused", category="cyber")
    out = await _run(K1, llm)
    assert out.error is not None and out.error.failure_class == "refusal"
    assert len(out.error.calls) == 1

    single = FakeLlm()
    single.create_queue.append(LlmRefusal("[single_shot] model refused", category="cyber"))
    out = await _run(K4, single)
    assert out.error is not None and out.error.failure_class == "refusal"
    assert len(out.error.calls) == 1


async def test_served_model_mismatch_is_flagged() -> None:
    out = await _run(K1, _four_stage_llm(), served=lambda req: {"model": "claude-haiku-4-5"})
    assert out.row is None and out.error is not None
    assert out.error.failure_class == "served_model_mismatch"
    assert "claude-haiku-4-5" in out.error.detail and len(out.error.calls) == 6
    assert out.fork_point is None and out.staged is None


async def test_dated_snapshot_of_the_requested_model_is_no_mismatch() -> None:
    out = await _run(K1, _four_stage_llm(), served=lambda req: {"model": req + "-20261101"})
    assert out.error is None and out.row is not None and out.row.fallback_used is False


async def test_fallback_run_is_a_result_row_marked_fallback() -> None:
    out = await _run(K1, _four_stage_llm(),
                     served=lambda req: {"model": "claude-opus-5-5", "fallback_used": True})
    assert out.error is None and out.row is not None
    assert out.row.fallback_used is True


# --- single-shot runs ------------------------------------------------------------------------


async def test_k4_reply_gets_only_the_id_check() -> None:
    llm = FakeLlm()
    llm.create_queue += [
        fake_message(tool_use_block("search_catalog", {"search": "grades"}),
                     stop_reason="tool_use"),
        fake_message(text_block("Use 0123456789abcdef01234567."), stop_reason="end_turn"),
    ]
    seen: list[StageModels] = []
    out = await run_one(SCENARIO, K4, 1, mcp=_mcp(), seed=SEED,
                        llm_factory=_factory(llm, seen))

    assert seen == [K4.models]
    assert out.row is not None and out.staged is None and out.fork_point is None
    assert out.row.checks["no_invented_ids"] is False   # the id is not in the (empty) seed
    assert [k for k, v in out.row.checks.items() if v is not None] == ["run_completed",
                                                                     "no_invented_ids"]
    assert out.row.exclusions == {} and out.row.tool_calls == 1 and len(out.row.calls) == 2
    assert out.row.reply == "Use 0123456789abcdef01234567."
    assert [s["name"] for s in out.trace["stages"]] == ["single-shot"]


async def test_unfinished_agent_is_a_failed_result_row() -> None:
    llm = FakeLlm()
    llm.create_queue += [fake_message(text_block("Looking at 0123456789abcdef01234567"),
                                      tool_use_block("search_catalog", {"search": "x"}),
                                      stop_reason="tool_use")
                         for _ in range(agent.MAX_TURNS)]
    out = await _run(K4, llm)
    assert out.error is None and out.row is not None
    row = out.row
    assert row.passed is False and row.status == "ok"
    assert row.checks["run_completed"] is False
    assert row.checks["no_invented_ids"] is False   # judged on the partial reply
    assert row.failure is not None and "MAX_TURNS" in row.failure
    assert row.reply == "Looking at 0123456789abcdef01234567"
    assert len(row.calls) == agent.MAX_TURNS and row.tool_calls == agent.MAX_TURNS
    assert out.staged is None and out.fork_point is None


async def test_max_tokens_marks_the_row_truncated() -> None:
    llm = FakeLlm()
    llm.create_queue.append(fake_message(text_block("Partial ans"), stop_reason="max_tokens"))
    out = await _run(K4, llm)
    assert out.row is not None and out.row.status == "truncated"

    four = _four_stage_llm()
    four.create_queue[-1] = fake_message(text_block("found"), stop_reason="max_tokens")
    out = await _run(K1, four)
    assert out.row is not None and out.row.status == "truncated"


async def test_row_cost_is_left_to_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    def untouchable(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("run_one must not touch the ledger")

    for name in ("__init__", "record_calls", "record_usage", "require"):
        monkeypatch.setattr(ledger.CostLedger, name, untouchable)

    out = await _run(K1, _four_stage_llm())
    assert out.row is not None and out.row.cost_usd == 0.0
    failed = await _run(K2, _fork_llm())
    assert failed.error is not None and failed.error.cost_usd == 0.0


async def test_cancellation_is_not_swallowed() -> None:
    llm = _four_stage_llm()

    async def cancelled(stage: str, **kwargs: Any) -> Any:
        raise asyncio.CancelledError

    llm.parse = cancelled  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await _run(K1, llm)


async def test_timeout_raised_inside_a_stage_is_a_timeout() -> None:
    llm = _four_stage_llm()
    llm.parse_queue[2] = TimeoutError()
    out = await _run(K1, llm)
    assert out.error is not None and out.error.failure_class == "timeout"


def _transport_mcp() -> FakeMcp:
    mcp = _mcp()
    mcp._handlers["validate_offering"] = lambda a: httpx.ConnectError("validator gone")
    return mcp


async def test_transport_failure_of_a_tool_is_an_error_row_not_a_score() -> None:
    out = await _run(K1, _four_stage_llm(), _transport_mcp())
    assert out.row is None and out.error is not None
    assert out.error.failure_class == "tool_transport"
    assert "validate_offering" in out.error.detail and "ConnectError" in out.error.detail
    assert len(out.error.calls) == 6
    assert out.staged is None and out.fork_point is None


async def test_mcp_timeout_counts_as_transport_but_a_tool_error_does_not() -> None:
    timed_out = ToolError("tool validate_offering timed out after 180s")
    timed_out.__cause__ = TimeoutError()
    mcp = _mcp()
    mcp._handlers["validate_offering"] = lambda a: timed_out
    out = await _run(K1, _four_stage_llm(), mcp)
    assert out.error is not None and out.error.failure_class == "tool_transport"

    answered = _mcp()
    answered._handlers["validate_offering"] = lambda a: ToolError("Validator 500")
    out = await _run(K1, _four_stage_llm(), answered)
    assert out.error is None and out.row is not None


async def test_k2_validator_refusal_is_not_a_transport_failure() -> None:
    k1 = await _run(K1, _four_stage_llm())
    assert k1.fork_point is not None
    # NoValidatorMcp refuses before the inner MCP is reached, so its broken validator never
    # answers; the refusal itself is a plain ToolError.
    out = await _run(K2, _fork_llm(), _transport_mcp(), fork=k1.fork_point)
    assert out.error is None and out.row is not None


async def test_a_factory_that_ignores_the_models_is_a_harness_error() -> None:
    out = await run_one(SCENARIO, K3, 1, mcp=_mcp(), seed=SEED,
                        llm_factory=lambda models: _four_stage_llm())
    assert out.row is None and out.error is not None
    assert out.error.failure_class == "harness_error"
    assert "decompose: requested fake, configured claude-sonnet-5-5" in out.error.detail


async def test_a_fork_point_rebuilt_from_the_stored_trace_equals_the_in_memory_one(
        tmp_path: Path) -> None:
    out = await _run(K1, _four_stage_llm())
    assert out.fork_point is not None
    store = RunStore(tmp_path)
    relative = store.write_trace(RunKey(scenario_id="s1", config="K1", rep=1), out.trace)
    stored = json.loads((tmp_path / relative).read_text(encoding="utf-8"))

    assert fork_point_from_trace(stored) == out.fork_point


def test_a_trace_without_a_decompose_output_has_no_fork_point() -> None:
    with pytest.raises(ValueError, match="decompose"):
        fork_point_from_trace({"scenario_id": "s1", "config": "K1", "rep": 1, "stages": []})
