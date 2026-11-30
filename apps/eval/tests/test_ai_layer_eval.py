"""Block B4: the AI layer's warning threshold. No test calls the API: the client is a fake with
scripted parsed outputs and usage (`judge_fixtures.FakeClient`)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from judge_fixtures import FakeClient, usage
from validator import aggregator as validator_aggregator
from validator.aggregator import WARNING_CONFIDENCE, Aggregator
from validator.layers.ai_assessment import DEFAULT_MODEL, AiAssessmentDraft
from validator.models import OverallStatus
from validator.ontology_loader import OntologyLoader

from evalkit import ai_layer_eval, cli
from evalkit.ai_layer_eval import (
    AI_LAYER_BLOCK,
    AI_LAYER_DIR,
    ERRORS_FILE,
    ROWS_FILE,
    THRESHOLDS,
    AiErrorRow,
    AiRecord,
    AiRow,
    MeteredClient,
    current_rows,
    load_records,
    pending,
    record_sha256,
    run_ai_layer,
    sweep,
)
from evalkit.cli import main
from evalkit.configs import INITIAL_AI_LAYER_ESTIMATE_USD
from evalkit.jsonl import read_models
from evalkit.ledger import LEDGER_FILE, CostLedger, LedgerEntry
from evalkit.prices import load_prices
from evalkit.record_mutation import outcome_of
from evalkit.report import SUMMARY_FILE


def _row(id: str, label: str, match: bool, confidence: float) -> AiRow:
    return AiRow(id=id, profile="edu:CourseGradeRecord", label=label,  # type: ignore[arg-type]
                 is_semantic_match=match, confidence=confidence, rationale="r",
                 record_sha256="0" * 64)


def _assessment(match: bool = False, confidence: float = 0.9, *, stop: str = "end_turn",
                model: str = "claude-sonnet-5-5-20261001", output_tokens: int = 200
                ) -> SimpleNamespace:
    draft = AiAssessmentDraft(is_semantic_match=match, confidence=confidence,
                              rationale="Indoklás.", suggestions=[])
    return SimpleNamespace(parsed_output=draft, stop_reason=stop, model=model,
                           usage=usage(output_tokens=output_tokens), content=[])


def _ledger(tmp_path: Path, budget_usd: float = 50.0) -> CostLedger:
    return CostLedger(tmp_path / LEDGER_FILE, load_prices(), budget_usd=budget_usd)


def _entries(tmp_path: Path) -> list[LedgerEntry]:
    return read_models(tmp_path / LEDGER_FILE, LedgerEntry)


async def test_every_record_is_shacl_valid_without_the_ai_layer() -> None:
    loader = OntologyLoader()
    aggregator = Aggregator(loader, ai=None)
    records = load_records()
    assert len(records) == 40
    assert len({r.id for r in records}) == 40
    for record in records:
        result = await aggregator.validate(record.record, record.profile, record.id)
        assert outcome_of(result) == "conforms", (record.id, result.shacl_violations)
        assert result.overall_status == OverallStatus.VALID, record.id
        assert loader.unmapped_keys(record.profile, record.record) == [], record.id


def test_records_are_balanced() -> None:
    records = load_records()
    profiles = OntologyLoader().profiles(kind="record")
    assert Counter(r.profile for r in records) == {p: 10 for p in profiles}
    for profile in profiles:
        labels = Counter(r.label for r in records if r.profile == profile)
        assert labels == {"plausible": 5, "implausible": 5}, profile
    assert all(r.note.strip() for r in records)


def test_no_record_copies_a_valid_starting_record() -> None:
    from evalkit.record_sources import valid_seed_records

    seeds = [s.record for s in valid_seed_records()]
    assert not [r.id for r in load_records() if r.record in seeds]


def test_sweep_on_a_known_set() -> None:
    rows = [_row("a", "implausible", False, 0.95), _row("b", "implausible", False, 0.7),
            _row("c", "plausible", False, 0.65), _row("d", "plausible", True, 0.99)]
    by_threshold = {r.threshold: r for r in sweep(rows)}
    low, high = by_threshold[0.6], by_threshold[0.9]
    assert (low.warned, low.true_positive, low.recall) == (3, 2, 1.0)
    assert low.precision == pytest.approx(2 / 3)
    assert (high.warned, high.true_positive, high.precision, high.recall) == (1, 1, 1.0, 0.5)
    assert [r.threshold for r in sweep(rows)] == list(THRESHOLDS)


def test_a_confidence_equal_to_the_threshold_is_warned() -> None:
    rows = [_row("a", "implausible", False, 0.6), _row("b", "implausible", False, 0.9)]
    by_threshold = {r.threshold: r for r in sweep(rows)}
    assert (by_threshold[0.6].warned, by_threshold[0.9].warned) == (2, 1)


def test_a_shipped_threshold_outside_the_sweep_is_an_error(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(validator_aggregator, "WARNING_CONFIDENCE", 0.82)
    with pytest.raises(ValueError, match="0.82"):
        sweep([_row("a", "implausible", False, 0.95)])


def test_a_zero_denominator_is_no_value() -> None:
    [row] = [r for r in sweep([_row("d", "plausible", True, 0.99)]) if r.threshold == 0.6]
    assert (row.warned, row.precision, row.recall) == (0, None, None)


def test_shipped_threshold_is_read_from_the_validator(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [_row("a", "implausible", False, 0.95)]
    assert [r.threshold for r in sweep(rows) if r.shipped] == [WARNING_CONFIDENCE]
    monkeypatch.setattr(validator_aggregator, "WARNING_CONFIDENCE", 0.7)
    assert [r.threshold for r in sweep(rows) if r.shipped] == [0.7]


def test_metered_client_reports_usage_once_per_call() -> None:
    import asyncio

    inner = FakeClient([_assessment(), _assessment(model="claude-sonnet-5-5")])
    seen: list[tuple[str, Any]] = []
    client = MeteredClient(inner, lambda model, u: seen.append((model, u)))

    async def two() -> None:
        await client.beta.messages.parse(model="m", max_tokens=1)
        await client.beta.messages.parse(model="m", max_tokens=1)

    asyncio.run(two())
    assert [model for model, _ in seen] == ["claude-sonnet-5-5-20261001", "claude-sonnet-5-5"]
    assert all(u.output_tokens == 200 for _, u in seen)
    assert len(inner.beta.messages.calls) == 2


def _two_records() -> list[AiRecord]:
    records = load_records()
    return [next(r for r in records if r.label == "implausible"),
            next(r for r in records if r.label == "plausible")]


async def test_a_paid_run_writes_a_ledger_entry_then_a_row_per_record(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    records = _two_records()
    client = FakeClient([_assessment(False, 0.9), _assessment(True, 0.95)])
    real_append = ai_layer_eval.append_model
    booked_before_row: list[bool] = []

    def checked_append(path: Path, item: Any) -> None:
        if isinstance(item, AiRow):
            booked_before_row.append(item.id in {e.label for e in _entries(tmp_path)})
        real_append(path, item)

    monkeypatch.setattr(ai_layer_eval, "append_model", checked_append)
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=client, records=records)
    assert (report.rows, report.errors, report.refused) == (2, 0, 0)
    assert booked_before_row == [True, True]
    sent = client.beta.messages.calls
    assert [c["model"] for c in sent] == [DEFAULT_MODEL, DEFAULT_MODEL]
    entries = _entries(tmp_path)
    assert [(e.block, e.label, e.stage, e.model) for e in entries] == [
        (AI_LAYER_BLOCK, r.id, AI_LAYER_BLOCK, "claude-sonnet-5-5-20261001") for r in records]
    rows = read_models(tmp_path / AI_LAYER_DIR / ROWS_FILE, AiRow)
    assert [(r.id, r.label, r.is_semantic_match) for r in rows] == [
        (records[0].id, "implausible", False), (records[1].id, "plausible", True)]
    summary = (tmp_path / AI_LAYER_DIR / SUMMARY_FILE).read_text(encoding="utf-8")
    assert "–" not in summary and "—" not in summary
    assert "| 0,80 | 1 | 1 | 1 / 1 (100,0%) | 1 / 1 (100,0%) | igen |" in summary

    again = FakeClient([])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=again, records=records)
    assert (report.skipped, again.beta.messages.calls) == (2, [])


async def test_failed_assessment_is_an_error_row(tmp_path: Path) -> None:
    records = _two_records()
    client = FakeClient([_assessment(stop="max_tokens"), RuntimeError("connection reset")])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=client, records=records)
    assert (report.rows, report.errors) == (0, 2)
    assert not (tmp_path / AI_LAYER_DIR / ROWS_FILE).exists()
    errors = read_models(tmp_path / AI_LAYER_DIR / ERRORS_FILE, AiErrorRow)
    assert [e.id for e in errors] == [r.id for r in records]
    assert "stop_reason=max_tokens" in errors[0].detail
    assert "RuntimeError" in errors[1].detail
    # The truncated call's usage is charged as measured, the raised call an estimate.
    assert [e.estimated for e in _entries(tmp_path)] == [False, True]

    # A record with only error rows is sent again; one attempt per record per invocation.
    retry = FakeClient([_assessment(False, 0.9), _assessment(True, 0.9)])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=retry, records=records)
    assert (report.rows, report.skipped) == (2, 0)
    labels = [e.label for e in _entries(tmp_path)]
    assert labels[2:] == [f"{records[0].id}#2", f"{records[1].id}#2"]


async def test_an_interrupted_call_is_booked_before_it_propagates(tmp_path: Path) -> None:
    records = _two_records()
    client = FakeClient([KeyboardInterrupt()])
    with pytest.raises(KeyboardInterrupt):
        await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path), client=client,
                           records=records)
    entries = _entries(tmp_path)
    assert [(e.label, e.estimated) for e in entries] == [(records[0].id, True)]
    assert not (tmp_path / AI_LAYER_DIR / ROWS_FILE).exists()
    assert not (tmp_path / "ledger.jsonl.lock").exists()


def test_metered_client_reports_a_raised_call_as_a_failure_only() -> None:
    import asyncio

    seen: list[str] = []
    failures: list[BaseException] = []
    client = MeteredClient(FakeClient([RuntimeError("down")]),
                           lambda model, u: seen.append(model), failures.append)

    async def one() -> None:
        await client.beta.messages.parse(model="m", max_tokens=1)

    with pytest.raises(RuntimeError):
        asyncio.run(one())
    assert seen == [] and [type(f) for f in failures] == [RuntimeError]


def _implausible(n: int) -> list[AiRecord]:
    return [r for r in load_records() if r.label == "implausible"][:n]


async def test_two_failed_calls_in_a_row_stop_the_run(tmp_path: Path) -> None:
    client = FakeClient([RuntimeError("no key"), RuntimeError("no key"), _assessment()])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=client, records=_implausible(4))
    assert len(client.beta.messages.calls) == 2
    assert (report.errors, report.stopped_after_failures) == (2, 2)


async def test_a_success_resets_the_failure_count_and_a_wrong_model_is_a_failure(
        tmp_path: Path) -> None:
    client = FakeClient([RuntimeError("x"), _assessment(), _assessment(model="claude-opus-5-5"),
                         _assessment(stop="max_tokens"), _assessment()])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=client, records=_implausible(5))
    assert len(client.beta.messages.calls) == 4
    assert (report.rows, report.errors, report.stopped_after_failures) == (1, 3, 1)


async def test_a_row_of_a_changed_record_is_stale(tmp_path: Path) -> None:
    records = _two_records()
    out = tmp_path / AI_LAYER_DIR
    await run_ai_layer(out, ledger=_ledger(tmp_path),
                       client=FakeClient([_assessment(False, 0.9), _assessment(True, 0.9)]),
                       records=records)
    changed = [records[0].model_copy(update={"note": "más", "label": "plausible"}), records[1]]
    todo, done, stale = pending(changed, out)
    assert ([r.id for r in todo], done, stale) == ([records[0].id], 1, 1)
    rows = read_models(out / ROWS_FILE, AiRow)
    assert [r.id for r in current_rows(rows, changed)] == [records[1].id]
    assert rows[1].record_sha256 == record_sha256(records[1])

    again = FakeClient([_assessment(True, 0.9)])
    report = await run_ai_layer(out, ledger=_ledger(tmp_path), client=again, records=changed)
    assert (report.rows, report.skipped, len(again.beta.messages.calls)) == (1, 1, 1)
    summary = (out / SUMMARY_FILE).read_text(encoding="utf-8")
    assert "Elavult sor" in summary


async def test_a_served_model_other_than_the_requested_is_an_error_row(tmp_path: Path) -> None:
    records = _two_records()[:1]
    client = FakeClient([_assessment(model="claude-opus-5-5")])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=_ledger(tmp_path),
                                client=client, records=records)
    assert (report.rows, report.errors) == (0, 1)
    [error] = read_models(tmp_path / AI_LAYER_DIR / ERRORS_FILE, AiErrorRow)
    assert error.model == "claude-opus-5-5" and "claude-opus-5-5" in error.detail
    assert [e.model for e in _entries(tmp_path)] == ["claude-opus-5-5"]


async def test_the_budget_stops_before_a_call_it_does_not_cover(tmp_path: Path) -> None:
    records = _two_records()
    # Room for the initial estimate of both, but the first call costs far more (0.2 USD).
    ledger = _ledger(tmp_path, budget_usd=4.0 + 3 * INITIAL_AI_LAYER_ESTIMATE_USD)
    client = FakeClient([_assessment(output_tokens=20000), _assessment()])
    report = await run_ai_layer(tmp_path / AI_LAYER_DIR, ledger=ledger, client=client,
                                records=records)
    assert (report.rows, report.refused) == (1, 1)
    assert len(client.beta.messages.calls) == 1


def test_the_estimate_is_the_initial_one_then_from_the_dearest_measured(tmp_path: Path) -> None:
    from evalkit.scenario_eval import ESTIMATE_FACTOR

    ledger = _ledger(tmp_path)
    assert ai_layer_eval.record_estimate(ledger) == INITIAL_AI_LAYER_ESTIMATE_USD
    with ledger.paid_session():
        ledger.record_usage(AI_LAYER_BLOCK, "x", model="claude-sonnet-5-5",
                            stage=AI_LAYER_BLOCK, input_tokens=1000, output_tokens=1000)
    assert ai_layer_eval.record_estimate(ledger) == pytest.approx(ESTIMATE_FACTOR * 0.012)


def test_dry_run_makes_no_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                               capsys: pytest.CaptureFixture[str]) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a dry run constructed a client")

    monkeypatch.setattr(cli, "AsyncAnthropic", refuse)
    assert main(["ai-layer", "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "to send: 40, already done: 0" in out
    assert f"estimate: {40 * INITIAL_AI_LAYER_ESTIMATE_USD:.4f} USD" in out
    assert "--paid" in out
    assert list(tmp_path.iterdir()) == []


def test_the_paid_command_runs_inside_a_session(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [_assessment(r.label == "plausible", 0.9) for r in load_records()]
    client = FakeClient(responses)
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["ai-layer", "--paid", "--results-dir", str(tmp_path)]) == 0
    assert len(read_models(tmp_path / AI_LAYER_DIR / ROWS_FILE, AiRow)) == 40
    assert not (tmp_path / "ledger.jsonl.lock").exists()
    summary = (tmp_path / AI_LAYER_DIR / SUMMARY_FILE).read_text(encoding="utf-8")
    assert "| 0,80 |" in summary


def test_the_command_exits_3_when_the_budget_refuses_calls(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    # Available 0.55 USD covers the initial estimate of 40 records (0.5); each call costs 0.2,
    # so after two calls the rest (0.15) no longer covers 1.5 x 0.2.
    client = FakeClient([_assessment(output_tokens=20000) for _ in range(40)])
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["ai-layer", "--paid", "--budget-usd", "4.55",
                 "--results-dir", str(tmp_path)]) == 3
    assert len(client.beta.messages.calls) == 2
    assert "stopped by the budget: 38 records" in capsys.readouterr().err


def test_the_command_exits_1_after_two_failed_calls_in_a_row(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    client = FakeClient([RuntimeError("no key"), RuntimeError("no key")])
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["ai-layer", "--paid", "--results-dir", str(tmp_path)]) == 1
    assert len(client.beta.messages.calls) == 2
    err = capsys.readouterr().err
    assert "2 failed calls in a row" in err and "38 records were not sent" in err


def test_the_dry_run_prints_the_stale_rows(tmp_path: Path,
                                          capsys: pytest.CaptureFixture[str]) -> None:
    from evalkit.jsonl import append_model

    record = load_records()[0]
    append_model(tmp_path / AI_LAYER_DIR / ROWS_FILE, AiRow(
        id=record.id, profile=record.profile, label=record.label, is_semantic_match=True,
        confidence=0.9, rationale="r", record_sha256="0" * 64))
    assert main(["ai-layer", "--results-dir", str(tmp_path)]) == 0
    assert "to send: 40, already done: 0, stale rows: 1" in capsys.readouterr().out
