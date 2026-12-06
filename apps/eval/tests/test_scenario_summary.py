import re
from pathlib import Path
from typing import Any

from orchestrator.models import LlmCall

from evalkit.end_state import END_STATE_KEYS
from evalkit.prices import call_cost_usd, load_prices
from evalkit.report import fmt_usd
from evalkit.rows import RESULTS_FILE, ErrorRow, ResultRow, RunKey, RunStore
from evalkit.scenario_eval import CANCELLED_DETAIL, no_fork_detail
from evalkit.scenario_summary import scenario_summary
from evalkit.scenarios import Expectation, Scenario
from evalkit.stats import NO_VALUE, bootstrap_ci, format_rate

PRICES = load_prices()
SCENARIOS = [Scenario(id=i, lang="hu", tags=["happy"], text="t",
                      expect=Expectation(layers=["data_source"])) for i in ("s1", "s2")]


def _row(scenario_id: str, config: str, rep: int, passed: bool, **fields: Any) -> ResultRow:
    values: dict[str, Any] = {
        "key": RunKey(scenario_id=scenario_id, config=config, rep=rep), "block": "scenarios",
        "tags": ["happy"], "status": "ok", "checks": {"run_completed": True}, "passed": passed,
        "calls": [], "duration_ms": 1000, "tool_calls": 0, "fallback_used": False,
        "forked_from": None, "trace_file": None, "reply": "r",
    }
    values.update(fields)
    return ResultRow(**values)


def _error(scenario_id: str, config: str, rep: int, failure_class: Any,
           detail: str = "d", cost: float = 0.0) -> ErrorRow:
    return ErrorRow(key=RunKey(scenario_id=scenario_id, config=config, rep=rep),
                    block="scenarios", failure_class=failure_class, detail=detail, calls=[],
                    cost_usd=cost)


def _written(tmp_path: Path, rows: list[ResultRow],
             errors: tuple[ErrorRow, ...] | list[ErrorRow] = ()) -> RunStore:
    """The rows as a hand-written results.jsonl, read back by a new store."""
    directory = tmp_path / "scenarios"
    directory.mkdir(parents=True)
    (directory / RESULTS_FILE).write_text("".join(r.model_dump_json() + "\n" for r in rows),
                                          encoding="utf-8", newline="\n")
    store = RunStore(directory)
    for error in errors:
        store.append_error(error)
    return RunStore(directory)


def _section(text: str, heading: str) -> list[str]:
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"## {heading}"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
               len(lines))
    return lines[start + 1:end]


def _line(text: str, heading: str, prefix: str) -> str:
    return next(line for line in _section(text, heading) if line.startswith(prefix))


def test_summary_recomputes_from_rows(tmp_path: Path) -> None:
    rows = [_row("s1", "K1", 1, True), _row("s1", "K1", 2, False), _row("s2", "K1", 1, True),
            _row("s2", "K1", 2, True), _row("s1", "K2", 1, False), _row("s2", "K2", 1, True)]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS)

    _, low, high = bootstrap_ci({"s1": [1.0, 0.0], "s2": [1.0, 1.0]})
    k1 = _line(text, "Sikeres futások aránya", "| K1 |")
    assert k1 == f"| K1 | 3 / 4 (75,0%) | [{format_rate(low)}; {format_rate(high)}] | 50,0 |"
    k2 = _line(text, "Sikeres futások aránya", "| K2 |")
    assert k2.startswith("| K2 | 1 / 2 (50,0%) |") and k2.endswith("| 70,7 |")
    assert "1/√n" in "\n".join(_section(text, "Sikeres futások aránya"))

    diff = _line(text, "Párosított különbség", "| K2 |")
    assert diff.startswith("| K2 | K1 | 2 | -50,0 |")
    assert text == scenario_summary(_written(tmp_path / "again", rows), SCENARIOS)


def test_summary_counts_none_checks_separately(tmp_path: Path) -> None:
    rows = [_row("s1", "K1", 1, True, checks={"search_found": True}),
            _row("s1", "K1", 2, True, checks={"search_found": None}),
            _row("s2", "K1", 1, True, checks={"search_found": None}),
            _row("s2", "K1", 2, False, checks={"search_found": False})]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS)
    assert _line(text, "Ellenőrzésenként", "| search_found |") == (
        "| search_found | 1 / 2 (50,0%), n. é.: 2 |")


def test_summary_flags_unfinished_and_partly_unvalidated_rows(tmp_path: Path) -> None:
    unfinished = {"run_completed": False}
    rows = [_row("s1", "K1", 1, True, tool_errors={"validate_offering": 2}),
            _row("s2", "K1", 1, False),
            _row("s1", "K2", 1, True, tool_errors={"validate_offering": 3}),
            _row("s1", "K3", 1, False, checks=unfinished, failure="decompose: no layers",
                 status="truncated", fallback_used=True)]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS)
    heading = "Kísérő számok"
    assert _line(text, heading, "| K1 |") == "| K1 | 2 | 0 | 0 | 0 | 1 | 0 / 1 (0,0%) |"
    assert _line(text, heading, "| K2 |") == "| K2 | 1 | 0 | 0 | 0 | nem jelölt | nem jelölt |"
    assert _line(text, heading, "| K3 |") == "| K3 | 1 | 1 | 1 | 1 | 0 | 0 / 1 (0,0%) |"


def test_single_shot_configs_are_not_flagged(tmp_path: Path) -> None:
    rows = [_row("s1", "K4", 1, True, tool_errors={"validate_offering": 1}),
            _row("s1", "K4s", 1, True, tool_errors={"validate_offering": 1})]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS)
    heading = "Kísérő számok"
    for config in ("K4", "K4s"):
        assert _line(text, heading, f"| {config} |") == (
            f"| {config} | 1 | 0 | 0 | 0 | nem jelölt | nem jelölt |")
    assert "a K4 és a K4s hívásai a modell sajátjai" in " ".join(_section(text, heading))


def test_paired_table_follows_the_comparisons(tmp_path: Path) -> None:
    rows = [_row("s1", "K1", 1, True), _row("s2", "K1", 1, True),
            _row("s1", "K3", 1, False), _row("s2", "K3", 1, True),
            _row("s1", "K4s", 1, True), _row("s2", "K4s", 1, True),
            _row("s1", "K2", 2, True)]          # rep 2 has no K1: K2 has no pair
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS)
    section = _section(text, "Párosított különbség")
    lines = [line for line in section if re.match(r"\| K\d", line)]
    # `passed` is not comparable across modes: K4s against K3 and K1 is left out here.
    assert [line.split(" | ")[:2] for line in lines] == [["| K3", "K1"]]
    body = "\n".join(section)
    assert "`outcome_ok`" in body and "egylövetű" in body
    assert "ugyanazon a modellen" not in body and "a modellek is eltérnek" not in body
    assert "| K2 |" not in body and "| K4 |" not in body


def test_mixed_mode_pairs_only_in_the_outcome_table(tmp_path: Path) -> None:
    rows = [_row("s1", "K1", 1, True), _row("s2", "K1", 1, True),
            _row("s1", "K3", 1, False), _row("s2", "K3", 1, True),
            _row("s1", "K4s", 1, True), _row("s2", "K4s", 1, True)]
    grades = [_grade(row, True) for row in rows]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS, grades=grades)

    passed_lines = [line for line in _section(text, "Párosított különbség")
                    if re.match(r"\| K\d", line)]
    assert [line.split(" | ")[:2] for line in passed_lines] == [["| K3", "K1"]]
    outcome = _section(text, "Bíráló: párosított különbség")
    outcome_lines = [line for line in outcome if re.match(r"\| K\d", line)]
    assert [line.split(" | ")[:2] for line in outcome_lines] == [
        ["| K3", "K1"], ["| K4s", "K3"], ["| K4s", "K1"]]
    note = "\n".join(outcome)
    assert ("A K4s és a K3 összevetése az egylövetű ágenst és a lépcsőzött folyamatot "
            "hasonlítja össze ugyanazon a modellen (`claude-sonnet-5-5`)." in note)
    assert "A K4s és a K1 között a modellek is eltérnek." in note
    passes = "\n".join(_section(text, "Sikeres futások aránya"))
    assert "K4s" in passes and "két ellenőrzés" in passes


def test_pilot_only_config_is_listed_with_its_rows(tmp_path: Path) -> None:
    rows = [_row("s1", "K1", 1, True), _row("s1", "K4", 1, False),
            _row("s1", "K4s", 1, True)]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS)
    assert ("A K4 (az egylövetű ágens a `claude-fable-5-2` modellen) csak a próbafutásban "
            "futott" in text)
    passes = [line for line in _section(text, "Sikeres futások aránya")
              if re.match(r"\| K\d", line)]
    assert [line.split(" | ")[0] for line in passes] == ["| K1", "| K4", "| K4s"]
    paired = "\n".join(_section(text, "Párosított különbség"))
    assert "| K4 |" not in paired          # single-shot against four-stage: not on `passed`
    assert _line(text, "Hibasorok", "| api_error |") == "| api_error | 0 | 0 | 0 | 0 |"


def test_summary_tokens_and_costs_are_means_per_run(tmp_path: Path) -> None:
    def call(stage: str, input_tokens: int) -> LlmCall:
        return LlmCall(stage=stage, requested_model="m", model="m", input_tokens=input_tokens,
                       output_tokens=10, cache_read_input_tokens=4,
                       cache_creation_input_tokens=2, duration_ms=30, fallback_used=False,
                       stop_reason="end_turn")

    rows = [_row("s1", "K1", 1, True, calls=[call("decompose", 100), call("search", 50),
                                              call("search", 50)], cost_usd=0.5),
            _row("s2", "K1", 1, True, calls=[call("decompose", 300)], cost_usd=0.25,
                 duration_ms=3000)]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS, PRICES)

    def priced(*inputs: int) -> float:
        """The ledger's price of the calls above with these input token counts."""
        return sum(call_cost_usd(PRICES, "m", input_tokens=i, output_tokens=10, cache_read=4,
                                 cache_write=2)[0] for i in inputs)

    decompose = fmt_usd((priced(100) + priced(300)) / 2)
    assert _line(text, "Tokenek lépcsőnként", "| K1 | decompose |") == (
        f"| K1 | decompose | 2 | 200,0 | 10,0 | 4,0 | 2,0 | 30,0 | {decompose} |")
    assert _line(text, "Tokenek lépcsőnként", "| K1 | search |") == (
        f"| K1 | search | 1 | 100,0 | 20,0 | 8,0 | 4,0 | 60,0 | {fmt_usd(priced(50, 50))} |")
    assert decompose == "0,0020 USD"   # "m" has no price: the dearest rates of prices.json
    assert _line(text, "Költség és időtartam", "| K1 |") == (
        "| K1 | 2 | 0,3750 USD | 0,7500 USD | 2,0 |")


def test_summary_counts_errors_missing_forks_and_shows_the_end_state(tmp_path: Path) -> None:
    end_state = dict(zip(END_STATE_KEYS, (True, False, None), strict=True))
    rows = [_row("s1", "K1", 1, True, end_state=end_state), _row("s1", "K2", 2, True)]
    no_fork = no_fork_detail("K1")
    errors = [_error("s1", "K3", 1, "api_error", cost=0.5),
              _error("s1", "K3", 1, "timeout", cost=0.25),
              _error("s2", "K4", 1, "api_error"),
              _error("s2", "K2", 1, "harness_error", no_fork),
              _error("s1", "K2", 2, "harness_error", no_fork)]   # later run: not missing
    text = scenario_summary(_written(tmp_path, rows, errors), SCENARIOS)

    heading = "Hibasorok"
    assert _line(text, heading, "| api_error |") == "| api_error | 0 | 0 | 1 | 1 | 2 |"
    assert _line(text, heading, "| timeout |") == "| timeout | 0 | 0 | 1 | 0 | 1 |"
    assert _line(text, heading, "| harness_error |") == "| harness_error | 0 | 2 | 0 | 0 | 2 |"
    assert _line(text, heading, "| tool_transport |") == "| tool_transport | 0 | 0 | 0 | 0 | 0 |"
    assert any("0,7500 USD" in line for line in _section(text, heading))

    forks = "Elmaradt elágaztatott futások"
    assert _line(text, forks, "| K2 | 1 |") == "| K2 | 1 | 1 |"
    assert _line(text, forks, "| K2 | 2 |") == "| K2 | 2 | 0 |"

    assert _line(text, "Végállapot", "| s1 |") == "| s1 | igen | nem | n. é. |"
    assert _line(text, "Végállapot", "| Összesen |") == (
        f"| Összesen | 1 / 1 (100,0%) | 0 / 1 (0,0%) | {NO_VALUE} |")


def test_summary_of_an_empty_store_says_so(tmp_path: Path) -> None:
    text = scenario_summary(RunStore(tmp_path / "none"), SCENARIOS)
    assert "Még nincs eredménysor." in text


def test_summary_names_the_error_rows_that_are_no_failed_attempt(tmp_path: Path) -> None:
    rows = [_row("s1", "K1", 1, True), _row("s2", "K1", 1, False, checks=unfinished_checks()),
            _row("s1", "K2", 1, True)]
    errors = [_error("s1", "K1", 1, "harness_error", "end-state check: RuntimeError: down"),
              _error("s2", "K2", 1, "harness_error", no_fork_detail("K1")),
              _error("s1", "K3", 1, "harness_error", CANCELLED_DETAIL, cost=0.1)]
    text = scenario_summary(_written(tmp_path, rows, errors), SCENARIOS)

    errors_text = "\n".join(_section(text, "Hibasorok"))
    assert "`end-state check:` kezdetű sor" in errors_text and "(1 sor)" in errors_text
    assert "`no fork point:` kezdetű sor" in errors_text
    assert f"(`{CANCELLED_DETAIL}`) valódi kísérlet (1 sor)" in errors_text
    passes = "\n".join(_section(text, "Sikeres futások aránya"))
    assert "A 2 K1 sorból 1 fejeződött be, a K2 sorainak száma 1." in passes


def unfinished_checks() -> dict[str, bool | None]:
    return {"run_completed": False}


def _grade(row: ResultRow, outcome: bool | None, *, judged: bool = True,
           block: str = "scenarios", model: str = "", reply: str | None = None,
           **claims: bool | None) -> Any:
    from evalkit.judge import CLAIMS, Grade, reply_sha256

    values: dict[str, bool | None] = dict.fromkeys(CLAIMS, None)
    values.update(claims)
    key = row.key
    return Grade(custom_id=f"{key.scenario_id}__{key.config}__rep{key.rep}", key=key,
                 block=block, claims=values, evidence="e" if judged else "",
                 outcome_ok=outcome, model=model or ("claude-opus-5-5" if judged else ""),
                 judged=judged, reply_sha256=reply_sha256(reply if reply is not None
                                                          else row.reply))


def test_summary_without_grades_has_no_judge_section(tmp_path: Path) -> None:
    text = scenario_summary(_written(tmp_path, [_row("s1", "K1", 1, True)]), SCENARIOS)
    assert "Bíráló" not in text


def test_summary_judge_sections(tmp_path: Path) -> None:
    rows = [
        _row("s1", "K1", 1, True, checks={"run_completed": True, "policy_excludes": True,
                                          "chain_complete": True}),
        _row("s2", "K1", 1, True, checks={"run_completed": True, "policy_excludes": False,
                                          "chain_complete": None}),
        _row("s1", "K4", 1, False), _row("s2", "K4", 1, False),
        _row("s1", "K2", 1, False, fallback_used=True),
    ]
    grades = [
        _grade(rows[0], True, recommends_excluded=False, recommends_acceptable=True,
               language_matches=True),
        _grade(rows[1], False, recommends_excluded=False, recommends_acceptable=False,
               language_matches=True),
        _grade(rows[2], True, recommends_acceptable=True, language_matches=False),
        _grade(rows[3], False, recommends_acceptable=False, language_matches=True),
        _grade(rows[4], None, judged=False),
        # Another block's grade with a key of this store is never counted (ruling 6).
        _grade(rows[2], False, block="injection", recommends_acceptable=False),
    ]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS, grades=grades)

    outcome = _section(text, "Bíráló: kimeneti mérce")
    k1 = next(line for line in outcome if line.startswith("| K1 |"))
    assert k1.startswith("| K1 | 2 | 1 / 2 (50,0%) |")
    k2 = next(line for line in outcome if line.startswith("| K2 |"))
    assert "| 1 |" in k2       # not judged: written by the judge's model
    k4 = next(line for line in outcome if line.startswith("| K4 |"))
    assert k4.startswith("| K4 | 2 | 1 / 2 (50,0%) |")
    paired = _line(text, "Bíráló: párosított különbség", "| K4 |")
    assert paired.startswith("| K4 | K1 | 2 | +0,0 |")

    claims = _line(text, "Bíráló: állításonként", "| language_matches |")
    assert claims.startswith("| language_matches | 2 / 2 (100,0%)")
    assert "1 / 2 (50,0%)" in claims

    agree = "\n".join(_section(text, "Bíráló és a kemény ellenőrzések"))
    # recommends_excluded False agrees with policy_excludes True (s1) and disagrees with
    # policy_excludes False (s2); chain_complete is None for s2, so n = 1 there.
    assert "| K1 | recommends_excluded / policy_excludes | 1 / 2 (50,0%) |" in agree
    assert "| K1 | recommends_acceptable / chain_complete | 1 / 1 (100,0%) |" in agree


def test_summary_drops_stale_grades_and_counts_fallback_verdicts_apart(tmp_path: Path) -> None:
    rows = [_row("s1", "K4", 1, True, reply="new reply"), _row("s2", "K4", 1, True),
            _row("s1", "K1", 1, True)]
    grades = [
        # A grade of the earlier reply of s1/K4: stale, the row is not yet graded.
        _grade(rows[0], True, reply="old reply", recommends_acceptable=True),
        # A verdict the server-side fallback served: counted apart, out of every rate.
        _grade(rows[1], True, model="claude-fable-5-2", recommends_acceptable=True),
        _grade(rows[2], False, model="claude-opus-5-5-20261101", recommends_acceptable=False),
    ]
    text = scenario_summary(_written(tmp_path, rows), SCENARIOS, grades=grades)

    k4 = _line(text, "Bíráló: kimeneti mérce", "| K4 |")
    assert k4 == "| K4 | 2 | nincs | nincs | 0 | 0 | 1 | 1 |"
    k1 = _line(text, "Bíráló: kimeneti mérce", "| K1 |")
    assert k1.startswith("| K1 | 1 | 0 / 1 (0,0%) |")      # a dated snapshot is the judge
    claims = _line(text, "Bíráló: állításonként", "| recommends_acceptable |")
    assert claims.endswith("| nincs, n. é.: 0 |")           # K4: nothing rated
    models = "\n".join(_section(text, "Bíráló: a bírálatot kiszolgáló modell"))
    assert "| `claude-fable-5-2` | 1 | nem |" in models
    assert "| `claude-opus-5-5-20261101` | 1 | igen |" in models
