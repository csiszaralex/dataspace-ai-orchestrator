import json
from pathlib import Path

import pytest

from evalkit.rows import ErrorRow, ResultRow, RunKey, RunStore


def _row(key: RunKey) -> ResultRow:
    return ResultRow(
        key=key,
        block="scenarios",
        tags=["happy"],
        status="ok",
        checks={"excluded_absent": True, "acceptable_present": None},
        passed=True,
        calls=[],
        duration_ms=1200,
        tool_calls=3,
        fallback_used=False,
        forked_from=None,
        trace_file=None,
        reply="A javasolt kurzus: X.",
    )


def _error(key: RunKey) -> ErrorRow:
    return ErrorRow(
        key=key, block="scenarios", failure_class="timeout", detail="no reply in 300 s", calls=[]
    )


def test_run_key_is_hashable_and_frozen() -> None:
    key = RunKey(scenario_id="s1", config="K1", rep=1)
    assert {key, RunKey(scenario_id="s1", config="K1", rep=1)} == {key}
    with pytest.raises(ValueError):
        key.rep = 2


def test_done_lists_only_result_rows(tmp_path: Path) -> None:
    store = RunStore(tmp_path / "scenarios")
    ok = RunKey(scenario_id="s1", config="K1", rep=1)
    failed = RunKey(scenario_id="s2", config="K1", rep=1)
    store.append(_row(ok))
    store.append_error(_error(failed))
    assert store.done() == {ok}
    assert [error.key for error in store.errors()] == [failed]


def test_append_refuses_a_duplicate_key(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    key = RunKey(scenario_id="s1", config="K1", rep=1)
    store.append(_row(key))
    with pytest.raises(ValueError):
        store.append(_row(key))
    with pytest.raises(ValueError):
        RunStore(tmp_path).append(_row(key))
    assert len(RunStore(tmp_path).rows()) == 1


def test_rows_survive_reopening_the_store(tmp_path: Path) -> None:
    key = RunKey(scenario_id="s1", config="K2", rep=3)
    forked = _row(key).model_copy(
        update={"forked_from": RunKey(scenario_id="s1", config="K1", rep=3), "cost_usd": 0.12}
    )
    store = RunStore(tmp_path)
    store.append(forked)
    store.append_error(_error(RunKey(scenario_id="s2", config="K2", rep=3)))

    reopened = RunStore(tmp_path)
    assert reopened.rows() == [forked]
    assert reopened.done() == {key}
    assert [error.failure_class for error in reopened.errors()] == ["timeout"]
    assert (tmp_path / "results.jsonl").is_file()
    assert (tmp_path / "errors.jsonl").is_file()


def test_exclusions_default_to_empty_and_survive_the_store(tmp_path: Path) -> None:
    plain = _row(RunKey(scenario_id="s1", config="K1", rep=1))
    assert plain.exclusions == {}
    excluded = _row(RunKey(scenario_id="s2", config="K1", rep=1)).model_copy(
        update={"exclusions": {"a" * 24: "found_then_excluded"}}
    )
    store = RunStore(tmp_path)
    store.append(plain)
    store.append(excluded)
    assert RunStore(tmp_path).rows() == [plain, excluded]


def test_malformed_results_line_names_file_and_line(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    store.append(_row(RunKey(scenario_id="s1", config="K1", rep=1)))
    with (tmp_path / "results.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write('{"key": {"scenario_id": "s2"')
    with pytest.raises(ValueError, match=r"results\.jsonl.*line 2"):
        RunStore(tmp_path)


def test_malformed_errors_line_names_file_and_line(tmp_path: Path) -> None:
    (tmp_path / "errors.jsonl").write_text("not json\n", encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match=r"errors\.jsonl.*line 1"):
        RunStore(tmp_path)


@pytest.mark.parametrize("unsafe", ["a:b", "a/b", "..", ".", "a__b", "", "a_", "_a"])
@pytest.mark.parametrize("field", ["scenario_id", "config"])
def test_run_key_rejects_unsafe_ids(field: str, unsafe: str) -> None:
    values: dict[str, str | int] = {"scenario_id": "s1", "config": "K1", "rep": 1}
    values[field] = unsafe
    with pytest.raises(ValueError):
        RunKey.model_validate(values)


def test_run_key_accepts_dots_dashes_and_single_underscores() -> None:
    key = RunKey(scenario_id="hu.happy-path_01", config="K1", rep=1)
    assert key.scenario_id == "hu.happy-path_01"


def test_trace_file_name_is_derived_from_the_key(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    key = RunKey(scenario_id="s7", config="K4", rep=2)
    relative = store.write_trace(key, {"stages": [], "reply": "ok"})
    assert relative == "traces/s7__K4__rep2.json"
    assert json.loads((tmp_path / relative).read_text(encoding="utf-8")) == {
        "stages": [],
        "reply": "ok",
    }


def test_end_state_defaults_to_empty_and_survives_the_store(tmp_path: Path) -> None:
    plain = _row(RunKey(scenario_id="s1", config="K1", rep=1))
    assert plain.end_state == {}
    checked = _row(RunKey(scenario_id="s2", config="K1", rep=1)).model_copy(
        update={"end_state": {"registered_offering_inherits_policy": True,
                              "quality_on_planned_resource": None}}
    )
    store = RunStore(tmp_path)
    store.append(plain)
    store.append(checked)
    assert RunStore(tmp_path).rows() == [plain, checked]


def test_reload_sees_what_another_store_appended(tmp_path: Path) -> None:
    mine, other = RunStore(tmp_path), RunStore(tmp_path)
    key = RunKey(scenario_id="s1", config="K1", rep=1)
    other.append(_row(key))
    other.append_error(_error(RunKey(scenario_id="s2", config="K1", rep=1)))
    assert mine.done() == set()
    mine.reload()
    assert mine.done() == {key} and len(mine.errors()) == 1
    with pytest.raises(ValueError):
        mine.append(_row(key))
