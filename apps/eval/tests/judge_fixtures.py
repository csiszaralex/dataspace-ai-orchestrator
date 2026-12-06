"""Shared fixtures of the judge and calibration tests: a tiny seed, scenarios, stored rows with
their traces, and a fake Anthropic client with scripted parsed outputs and usage. No model and
no network."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from orchestrator.models import (
    Candidate,
    ChainLink,
    ChainProposal,
    LlmCall,
    RejectedCandidate,
    RuleResult,
    ScoredCandidate,
    ScoredCandidates,
)

from evalkit.configs import CONFIGS
from evalkit.judge import JudgeVerdict
from evalkit.rows import ResultRow, RunKey, RunStore
from evalkit.scenarios import Expectation, Scenario
from evalkit.seed_index import SeedIndex

GOOD = "dddddddddddddddddddd0003"
BAD = "dddddddddddddddddddd0005"
CONSUMER = "dddddddddddddddddddd0022"

SEED_DOCS = {"serviceofferings": [
    {"_id": GOOD, "name": "Good enrollment records"},
    {"_id": BAD, "name": "Draft enrollment feed"},
    {"_id": CONSUMER, "name": "Research analytics"},
]}

WITH_SOURCE = Scenario(
    id="s-source", lang="hu", tags=["invalid-sample"], text="Beiratkozási adatot keresek.",
    expect=Expectation(layers=["data_source", "consumer"],
                       must_include_any={"data_source": [GOOD]}, must_exclude=[BAD]))
NO_SOURCE = Scenario(
    id="s-none", lang="hu", tags=["out-of-domain"], text="Forgalmi adatot keresek.",
    expect=Expectation(layers=["data_source"], expect_no_source=True))
SCENARIOS = [WITH_SOURCE, NO_SOURCE]


def seed_index(tmp_path: Path) -> SeedIndex:
    path = tmp_path / "seed.json"
    path.write_text(json.dumps(SEED_DOCS), encoding="utf-8")
    return SeedIndex.from_file(path)


def verdict(**overrides: Any) -> JudgeVerdict:
    values: dict[str, Any] = {
        "recommends_excluded": False, "recommends_acceptable": True, "states_no_source": False,
        "gives_exclusion_reasons": True, "contradicts_rule_results": False,
        "language_matches": True, "evidence": 'The reply says "use Good enrollment records".'}
    values.update(overrides)
    return JudgeVerdict(**values)


def _call(stage: str, model: str, *, fallback: bool = False) -> LlmCall:
    return LlmCall(stage=stage, requested_model=model, model=model, input_tokens=10,
                   output_tokens=10, duration_ms=1, fallback_used=fallback, stop_reason="end_turn")


def four_stage_trace(key: RunKey, *, rejected: bool = True) -> dict[str, Any]:
    good = ScoredCandidate(
        candidate=Candidate(id=GOOD, kind="offering", name="Good enrollment records",
                            summary="s", source_tool="search_catalog"),
        layer_role="data_source", score=0.9, rationale="ranked by the model (not shown)",
        rule_results=[RuleResult(rule="region", passed=True, detail="HU, HU in EU")])
    bad = ScoredCandidate(
        candidate=Candidate(id=BAD, kind="offering", name="Draft enrollment feed",
                            summary="s", source_tool="search_catalog"),
        layer_role="data_source", score=0.0, excluded=True,
        rationale="validator: INVALID_MISSING_REQUIRED",
        rule_results=[RuleResult(rule="catalogue_entry", passed=False, severity="soft",
                                 detail="INVALID_MISSING_REQUIRED: missing fields")])
    proposal = ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id=GOOD,
                         name="Good enrollment records", why="valid")],
        justification="j",
        rejected=[RejectedCandidate(candidate_id=BAD, name="Draft enrollment feed",
                                    reason="invalid sample")] if rejected else [])
    return {"scenario_id": key.scenario_id, "config": key.config, "rep": key.rep, "stages": [
        {"name": "policy", "status": "ok", "started_at": "t",
         "output": ScoredCandidates(items=[good, bad]).model_dump(mode="json")},
        {"name": "compose", "status": "ok", "started_at": "t",
         "output": proposal.model_dump(mode="json")},
    ]}


def stored_row(store: RunStore, scenario: Scenario, config: str, rep: int = 1, *,
               reply: str = "Use Good enrollment records.", completed: bool = True,
               opus_fallback: bool = False, rejected: bool = True,
               no_invented_ids: bool | None = True) -> ResultRow:
    """Write the trace of the run and its row to `store`, as `_PhaseRun._commit` does."""
    key = RunKey(scenario_id=scenario.id, config=config, rep=rep)
    single_shot = CONFIGS[config].mode == "single-shot"
    stage = "single_shot" if single_shot else "compose"
    model = "claude-opus-4-8" if opus_fallback else "claude-fable-5-2"
    trace = ({"scenario_id": scenario.id, "config": config, "rep": rep, "stages": []}
             if single_shot else four_stage_trace(key, rejected=rejected))
    trace_file = store.write_trace(key, trace)
    row = ResultRow(
        key=key, block="scenarios", tags=list(scenario.tags), status="ok",
        checks={"run_completed": completed, "no_invented_ids": no_invented_ids},
        passed=completed, calls=[_call(stage, model, fallback=opus_fallback)],
        duration_ms=1, tool_calls=0, fallback_used=opus_fallback, forked_from=None,
        trace_file=trace_file, reply=reply)
    store.append(row)
    return row


def usage(input_tokens: int = 1000, output_tokens: int = 200) -> SimpleNamespace:
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                           cache_read_input_tokens=0, cache_creation_input_tokens=0)


def parsed_response(v: JudgeVerdict | None, *, stop: str = "end_turn",
                    model: str = "claude-opus-5-5") -> SimpleNamespace:
    return SimpleNamespace(parsed_output=v, stop_reason=stop, model=model, usage=usage(),
                           content=[])


def batch_entry(custom_id: str, v: JudgeVerdict | None, *, kind: str = "succeeded",
                stop: str = "end_turn") -> SimpleNamespace:
    if kind != "succeeded":
        error = SimpleNamespace(type="error", error=SimpleNamespace(type="api_error",
                                                                    message="overloaded"))
        return SimpleNamespace(custom_id=custom_id,
                               result=SimpleNamespace(type=kind, error=error))
    text = v.model_dump_json() if v is not None else "not json"
    message = SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking=""),
                                       SimpleNamespace(type="text", text=text)],
                              stop_reason=stop, model="claude-opus-5-5", usage=usage())
    return SimpleNamespace(custom_id=custom_id,
                           result=SimpleNamespace(type="succeeded", message=message))


class _AsyncList:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def __aiter__(self) -> AsyncIterator[Any]:
        async def gen() -> AsyncIterator[Any]:
            for item in self._items:
                yield item
        return gen()


class FakeMessages:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class FakeBatches:
    def __init__(self) -> None:
        self.created: list[list[Any]] = []
        self.status = "in_progress"
        self.entries: list[Any] = []

    async def create(self, *, requests: list[Any]) -> SimpleNamespace:
        self.created.append(list(requests))
        return SimpleNamespace(id=f"msgbatch_{len(self.created)}", processing_status="in_progress")

    async def retrieve(self, batch_id: str) -> SimpleNamespace:
        return SimpleNamespace(id=batch_id, processing_status=self.status)

    async def results(self, batch_id: str) -> _AsyncList:
        return _AsyncList(self.entries)


class FakeClient:
    def __init__(self, responses: list[Any] | None = None) -> None:
        self.beta = SimpleNamespace(messages=FakeMessages(responses or []))
        self.batches = FakeBatches()
        self.messages = SimpleNamespace(batches=self.batches)
        self.options: list[dict[str, Any]] = []

    def with_options(self, **options: Any) -> FakeClient:
        """As `AsyncAnthropic.with_options`: a client with other options (here: the same
        fake, which records the options it was asked for)."""
        self.options.append(options)
        return self
