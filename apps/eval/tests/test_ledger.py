import json
import os
from pathlib import Path

import pytest
from orchestrator.models import LlmCall

from evalkit.ledger import WORST_CASE_OUTPUT_TOKENS, BudgetExceeded, CostLedger, LedgerLocked
from evalkit.prices import Prices, cost_usd, load_prices


@pytest.fixture
def prices() -> Prices:
    return load_prices()


def _call(
    *,
    stage: str = "compose",
    model: str = "claude-opus-5-5",
    input_tokens: int = 1000,
    output_tokens: int = 500,
    cache_read: int = 0,
    stop_reason: str = "end_turn",
) -> LlmCall:
    return LlmCall(
        stage=stage,
        requested_model=model,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_input_tokens=cache_read,
        duration_ms=10,
        fallback_used=False,
        stop_reason=stop_reason,
    )


def _failed(*, stage: str = "compose", model: str = "claude-opus-5-5") -> LlmCall:
    return _call(
        stage=stage, model=model, input_tokens=0, output_tokens=0,
        stop_reason="exception:APITimeoutError",
    )


def _entries(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_record_usage_returns_the_priced_cost(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with ledger.paid_session():
        cost = ledger.record_usage(
            "judge", "case-1", model="claude-opus-5-5", stage="judge",
            input_tokens=10_000, output_tokens=2_000, batch=True,
        )
    # (10000 * 4 + 2000 * 20) / 1e6 = 0.08, halved by the batch multiplier.
    assert cost == pytest.approx(0.04)
    assert ledger.spent() == pytest.approx(0.04)


def test_record_calls_prices_by_the_served_model(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    call = _call(model="claude-sonnet-5-5", input_tokens=1_000_000, output_tokens=0)
    call = call.model_copy(update={"requested_model": "claude-opus-5-5", "fallback_used": True})
    with ledger.paid_session():
        assert ledger.record_calls("scenarios", "K1:s1:rep1", [call]) == pytest.approx(2.0)


def test_ledger_continues_from_an_existing_file(tmp_path: Path, prices: Prices) -> None:
    path = tmp_path / "results" / "ledger.jsonl"
    first = CostLedger(path, prices)
    with first.paid_session():
        first.record_calls(
            "scenarios", "K1:s1:rep1", [_call(input_tokens=1_000_000, output_tokens=0)]
        )
        first.record_usage(
            "judge", "case-1", model="claude-opus-5-5", stage="judge",
            input_tokens=0, output_tokens=100_000,
        )
    assert first.spent() == pytest.approx(6.0)

    reopened = CostLedger(path, prices)
    assert reopened.spent() == pytest.approx(6.0)
    with reopened.paid_session():
        reopened.record_usage(
            "judge", "case-2", model="claude-opus-5-5", stage="judge",
            input_tokens=0, output_tokens=50_000,
        )
    assert reopened.spent() == pytest.approx(7.0)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 3
    assert b"\r\n" not in path.read_bytes()
    assert CostLedger(path, prices).spent() == pytest.approx(7.0)


def test_require_raises_when_estimate_exceeds_available(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices, budget_usd=50.0, reserve_usd=4.0)
    with ledger.paid_session():
        # 1,137,500 output tokens of Opus at 20 USD per million = 22.75 USD; twice = 45.5 USD.
        for label in ("a", "b"):
            ledger.record_usage(
                "scenarios", label, model="claude-opus-5-5", stage="compose",
                input_tokens=0, output_tokens=1_137_500,
            )
        assert ledger.spent() == pytest.approx(45.5)
        assert ledger.available() == pytest.approx(0.5)
        with pytest.raises(BudgetExceeded):
            ledger.require(1.0, "pilot phase")
        ledger.require(0.4, "pilot phase")


def test_failed_call_is_priced_as_the_dearest_same_stage_call(
    tmp_path: Path, prices: Prices
) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    cheap = _call(stage="compose", input_tokens=10_000, output_tokens=1_000)
    dear = _call(stage="compose", input_tokens=50_000, output_tokens=5_000)
    other_stage = _call(stage="search", input_tokens=900_000, output_tokens=0)
    other_model = _call(stage="compose", model="claude-fable-5-2", input_tokens=900_000)
    dear_cost = cost_usd(prices, "claude-opus-5-5", input_tokens=50_000, output_tokens=5_000)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [cheap, dear, other_stage, other_model])
        charged = ledger.record_calls("scenarios", "K1:s2:rep1", [_failed(stage="compose")])
    assert charged == pytest.approx(dear_cost)


def test_failed_call_without_history_uses_the_worst_case(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [_call(stage="search")])
        charged = ledger.record_calls(
            "scenarios", "K1:s2:rep1", [_failed(stage="compose", model="claude-fable-5-2")]
        )
    expected = cost_usd(
        prices, "claude-fable-5-2", input_tokens=0, output_tokens=WORST_CASE_OUTPUT_TOKENS
    )
    assert expected == pytest.approx(0.64)
    assert charged == pytest.approx(expected)


def test_estimated_entries_are_marked(tmp_path: Path, prices: Prices) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = CostLedger(path, prices)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [_call(), _failed()])
    entries = _entries(path)
    assert [entry["estimated"] for entry in entries] == [False, True]
    assert entries[1]["stage"] == "compose"
    assert entries[1]["cost_usd"] == pytest.approx(entries[0]["cost_usd"])


def test_an_estimate_is_not_the_basis_of_a_later_estimate(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    worst = cost_usd(
        prices, "claude-opus-5-5", input_tokens=0, output_tokens=WORST_CASE_OUTPUT_TOKENS
    )
    measured = cost_usd(prices, "claude-opus-5-5", input_tokens=1_000, output_tokens=100)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [_failed()])
        ledger.record_calls(
            "scenarios", "K1:s2:rep1", [_call(input_tokens=1_000, output_tokens=100)]
        )
        charged = ledger.record_calls("scenarios", "K1:s3:rep1", [_failed()])
    assert charged == pytest.approx(measured)
    assert charged < worst


def test_max_observed_is_the_dearest_label_total(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    one_dollar = _call(input_tokens=250_000, output_tokens=0)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [one_dollar, one_dollar])
        ledger.record_calls("scenarios", "K1:s2:rep1", [one_dollar])
        ledger.record_calls("scenarios", "K2:s1:rep1", [one_dollar] * 5)
        ledger.record_calls("injection", "K1:s9:rep1", [one_dollar] * 7)
    assert ledger.max_observed("scenarios", "K1:") == pytest.approx(2.0)
    assert ledger.max_observed("scenarios", "K3:") is None


def test_second_paid_session_on_the_same_ledger_is_refused(
    tmp_path: Path, prices: Prices
) -> None:
    path = tmp_path / "ledger.jsonl"
    first = CostLedger(path, prices)
    second = CostLedger(path, prices)
    with first.paid_session():
        with pytest.raises(LedgerLocked) as raised:
            with second.paid_session():
                pass
    message = str(raised.value)
    assert "ledger.jsonl.lock" in message
    assert f"pid {os.getpid()}" in message
    assert "one paid process" in message


def test_lock_is_removed_after_the_session_also_on_error(tmp_path: Path, prices: Prices) -> None:
    path = tmp_path / "ledger.jsonl"
    lock = tmp_path / "ledger.jsonl.lock"
    ledger = CostLedger(path, prices)
    with ledger.paid_session():
        assert lock.is_file()
    assert not lock.exists()
    with pytest.raises(RuntimeError, match="boom"):
        with ledger.paid_session():
            raise RuntimeError("boom")
    assert not lock.exists()
    with ledger.paid_session():
        ledger.require(0.1, "after an error")


def test_session_exit_leaves_a_lock_it_does_not_own(tmp_path: Path, prices: Prices) -> None:
    lock = tmp_path / "ledger.jsonl.lock"
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with ledger.paid_session():
        # Someone removed our lock by hand and another process took a new one.
        lock.unlink()
        lock.write_text("pid 1 at another process\n", encoding="utf-8", newline="\n")
    assert lock.read_text(encoding="utf-8") == "pid 1 at another process\n"


def test_recording_outside_a_paid_session_raises(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with pytest.raises(RuntimeError, match="paid_session"):
        ledger.record_calls("scenarios", "K1:s1:rep1", [_call()])
    with pytest.raises(RuntimeError, match="paid_session"):
        ledger.record_usage(
            "judge", "c", model="claude-opus-5-5", stage="judge", input_tokens=1, output_tokens=1
        )
    with pytest.raises(RuntimeError, match="paid_session"):
        ledger.require(0.1, "outside")
    assert ledger.spent() == 0.0
    assert ledger.available() == pytest.approx(46.0)
    assert ledger.max_observed("scenarios", "K1:") is None
    assert not (tmp_path / "ledger.jsonl").exists()


def test_session_start_rereads_entries_written_by_another_instance(
    tmp_path: Path, prices: Prices
) -> None:
    path = tmp_path / "ledger.jsonl"
    early = CostLedger(path, prices, budget_usd=10.0, reserve_usd=0.0)
    other = CostLedger(path, prices)
    with other.paid_session():
        other.record_usage(
            "judge", "c", model="claude-opus-5-5", stage="judge",
            input_tokens=0, output_tokens=450_000,
        )
    with early.paid_session():
        with pytest.raises(BudgetExceeded):
            early.require(2.0, "phase")  # 9.0 USD spent by the other instance, 1.0 left


def test_spent_sees_entries_appended_by_another_instance(tmp_path: Path, prices: Prices) -> None:
    path = tmp_path / "ledger.jsonl"
    reader = CostLedger(path, prices)
    writer = CostLedger(path, prices)
    one_dollar = _call(input_tokens=250_000, output_tokens=0)
    with writer.paid_session():
        writer.record_calls("scenarios", "K1:s1:rep1", [one_dollar])
    assert reader.spent() == pytest.approx(1.0)
    assert reader.available() == pytest.approx(45.0)
    assert reader.max_observed("scenarios", "K1:") == pytest.approx(1.0)


def test_unknown_served_model_is_charged_the_dearest_rates_and_marked_estimated(
    tmp_path: Path, prices: Prices
) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = CostLedger(path, prices)
    call = _call(
        model="claude-opus-4-8", input_tokens=1_000_000, output_tokens=1_000_000,
        cache_read=1_000_000,
    )
    with ledger.paid_session():
        charged = ledger.record_calls("scenarios", "K1:s1:rep1", [call])
        usage = ledger.record_usage(
            "judge", "c", model="claude-unknown-9", stage="judge",
            input_tokens=0, output_tokens=1_000_000, batch=True,
        )
    # Dearest rates over prices.json: input 8 (fable), output 40 (fable), cache read 0.2.
    assert charged == pytest.approx(8.0 + 40.0 + 0.2)
    assert usage == pytest.approx(40.0 * 0.5)
    entries = _entries(path)
    assert [entry["model"] for entry in entries] == ["claude-opus-4-8", "claude-unknown-9"]
    assert [entry["estimated"] for entry in entries] == [True, True]


def test_failed_call_matches_a_dated_snapshot_of_its_model(
    tmp_path: Path, prices: Prices
) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    served = _call(model="claude-opus-5-5-20261101", input_tokens=10_000, output_tokens=1_000)
    measured = cost_usd(prices, "claude-opus-5-5", input_tokens=10_000, output_tokens=1_000)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [served])
        charged = ledger.record_calls("scenarios", "K1:s2:rep1", [_failed()])
    assert charged == pytest.approx(measured)


def test_failed_call_estimate_respects_the_batch_flag(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    sync_cost = cost_usd(prices, "claude-opus-5-5", input_tokens=10_000, output_tokens=1_000)
    big_batch = cost_usd(
        prices, "claude-opus-5-5", input_tokens=15_000, output_tokens=1_000, batch=True
    )
    with ledger.paid_session():
        ledger.record_calls("judge", "a", [_call(input_tokens=10_000, output_tokens=1_000)])
        # Only sync history: a failed batch call is the sync cost halved.
        assert ledger.record_calls("judge", "b", [_failed()], batch=True) == pytest.approx(
            sync_cost * 0.5
        )
        ledger.record_calls(
            "judge", "c", [_call(input_tokens=15_000, output_tokens=1_000)], batch=True
        )
        # Batch history exists now: the dearest batch entry, not the sync one halved.
        assert ledger.record_calls("judge", "d", [_failed()], batch=True) == pytest.approx(
            big_batch
        )
        # A failed sync call still uses the sync entry, not the batch ones.
        assert ledger.record_calls("judge", "e", [_failed()]) == pytest.approx(sync_cost)


def test_failed_call_with_only_batch_history_scales_up(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    batch_cost = cost_usd(
        prices, "claude-opus-5-5", input_tokens=10_000, output_tokens=1_000, batch=True
    )
    with ledger.paid_session():
        ledger.record_calls(
            "judge", "a", [_call(input_tokens=10_000, output_tokens=1_000)], batch=True
        )
        assert ledger.record_calls("judge", "b", [_failed()]) == pytest.approx(batch_cost / 0.5)


def test_malformed_ledger_line_names_file_and_line(tmp_path: Path, prices: Prices) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = CostLedger(path, prices)
    with ledger.paid_session():
        ledger.record_calls("scenarios", "K1:s1:rep1", [_call()])
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write('{"at": "2026-11-26T10:00:00+00:00", "blo')
    with pytest.raises(ValueError, match=r"ledger\.jsonl.*line 2"):
        CostLedger(path, prices)


def test_a_hold_reduces_available_and_survives_a_new_ledger_object(
        tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with ledger.paid_session():
        ledger.place_hold("batch-a", 2.5)
        assert ledger.available() == pytest.approx(46.0 - 2.5)
        with pytest.raises(BudgetExceeded):
            ledger.require(44.0, "more than the rest")
    assert ledger.spent() == 0.0
    assert not (tmp_path / "ledger.jsonl").exists()      # a hold is no ledger entry

    again = CostLedger(tmp_path / "ledger.jsonl", prices)
    assert again.holds() == {"batch-a": 2.5}
    assert again.available() == pytest.approx(43.5)
    with again.paid_session():
        again.release_hold("unknown")                    # a no-op
        assert again.holds() == {"batch-a": 2.5}
        again.release_hold("batch-a")
    assert again.available() == pytest.approx(46.0)
    assert again.holds() == {}


def test_holds_refuse_outside_a_session(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with pytest.raises(RuntimeError, match="paid_session"):
        ledger.place_hold("x", 1.0)
    with pytest.raises(RuntimeError, match="paid_session"):
        ledger.release_hold("x")


def test_max_observed_can_leave_out_estimated_entries_and_filter_the_flag(
        tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    with ledger.paid_session():
        ledger.record_calls("judge", "a", [_call(input_tokens=1000, output_tokens=0)])
        ledger.record_calls("judge", "b", [_failed(stage="judge")])     # worst-case estimate
        ledger.record_calls("judge", "c", [_call(input_tokens=3000, output_tokens=0)],
                            batch=True)
    measured = cost_usd(prices, "claude-opus-5-5", input_tokens=1000, output_tokens=0)
    batch = cost_usd(prices, "claude-opus-5-5", input_tokens=3000, output_tokens=0, batch=True)
    assert ledger.max_observed("judge", "") > measured          # the estimate counts here
    assert ledger.max_observed("judge", "", measured_only=True) == pytest.approx(batch)
    assert ledger.max_observed("judge", "", measured_only=True, batch=False) == pytest.approx(
        measured)
    assert ledger.max_observed_in_mode("judge", "", batch=True) == pytest.approx(batch)


def test_max_observed_in_mode_rescales_the_other_flag(tmp_path: Path, prices: Prices) -> None:
    ledger = CostLedger(tmp_path / "ledger.jsonl", prices)
    assert ledger.max_observed_in_mode("judge", "", batch=False) is None
    with ledger.paid_session():
        ledger.record_calls("judge", "c", [_call(input_tokens=3000, output_tokens=0)],
                            batch=True)
    batch = cost_usd(prices, "claude-opus-5-5", input_tokens=3000, output_tokens=0, batch=True)
    assert ledger.max_observed_in_mode("judge", "", batch=False) == pytest.approx(
        batch / prices.batch_multiplier)
