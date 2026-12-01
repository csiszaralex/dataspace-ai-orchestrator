import json
from pathlib import Path

import pytest

from evalkit import APP_DIR, cli
from evalkit.cli import SUBCOMMANDS, build_parser, main
from evalkit.ledger import DEFAULT_BUDGET_USD
from evalkit.scenario_eval import PhaseReport

NAMES = ["formal", "validator", "ai-layer", "scenarios", "judge", "gates", "injection", "inputs",
         "summary"]


def test_the_subcommand_names_are_the_agreed_ones() -> None:
    assert list(SUBCOMMANDS) == NAMES


# `gates` and `summary` call no model: they take only --results-dir of the shared flags.
@pytest.mark.parametrize("name", [n for n in NAMES if n not in ("gates", "summary")])
def test_every_subcommand_parses_with_the_shared_flags(name: str) -> None:
    args = build_parser().parse_args([name])
    assert args.command == name
    assert args.paid is False
    assert args.budget_usd == DEFAULT_BUDGET_USD == 50.0
    assert args.results_dir == APP_DIR / "results"

    args = build_parser().parse_args([name, "--paid", "--budget-usd", "12.5", "--results-dir", "x"])
    assert args.paid is True
    assert args.budget_usd == 12.5
    assert args.results_dir == Path("x")


def test_results_dir_default_is_the_app_directory() -> None:
    assert (APP_DIR / "pyproject.toml").is_file()
    assert APP_DIR.name == "eval"


def test_a_missing_subcommand_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as raised:
        main([])
    assert raised.value.code == 2


def test_the_scenarios_options_and_their_defaults() -> None:
    args = build_parser().parse_args(["scenarios", "--phase", "pilot"])
    assert (args.phase, args.rep, args.hold_usd, args.concurrency, args.timeout_s) == (
        "pilot", None, 0.0, 2, 600.0)
    assert args.mcp_url == "http://localhost:4000/mcp"
    assert args.stub_url == "http://localhost:8200/v1"
    assert args.validator_url == "http://localhost:8100"
    args = build_parser().parse_args(["scenarios", "--phase", "rep", "--rep", "2",
                                      "--hold-usd", "10.4"])
    assert (args.phase, args.rep, args.hold_usd) == ("rep", 2, 10.4)


def test_the_gates_options_and_their_defaults() -> None:
    args = build_parser().parse_args(["gates"])
    assert args.results_dir == APP_DIR / "results"
    assert args.mcp_url == "http://localhost:4000/mcp"
    assert args.stub_url == "http://localhost:8200/v1"
    assert not hasattr(args, "paid") and not hasattr(args, "budget_usd")
    with pytest.raises(SystemExit) as raised:
        build_parser().parse_args(["gates", "--paid"])
    assert raised.value.code == 2


def test_gates_runs_the_block_into_its_directory(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    async def fake_run_gates(out_dir: Path, *, mcp_url: str, stub_url: str) -> int:
        seen.update(out_dir=out_dir, mcp_url=mcp_url, stub_url=stub_url)
        return 1

    monkeypatch.setattr(cli, "run_gates", fake_run_gates)
    code = main(["gates", "--results-dir", str(tmp_path), "--mcp-url", "http://m/mcp",
                 "--stub-url", "http://s/v1"])
    assert code == 1
    assert seen == {"out_dir": tmp_path / "gates", "mcp_url": "http://m/mcp",
                    "stub_url": "http://s/v1"}


def test_the_summary_options_and_their_defaults() -> None:
    args = build_parser().parse_args(["summary"])
    assert args.results_dir == APP_DIR / "results"
    assert not hasattr(args, "paid") and not hasattr(args, "budget_usd")
    assert not hasattr(args, "mcp_url") and not hasattr(args, "stub_url")
    with pytest.raises(SystemExit) as raised:
        build_parser().parse_args(["summary", "--paid"])
    assert raised.value.code == 2


def test_summary_writes_the_chapter_summary(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "formal").mkdir()
    (tmp_path / "formal" / "summary.md").write_text("# A blokk\n", encoding="utf-8")
    assert main(["summary", "--results-dir", str(tmp_path)]) == 0
    text = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert text.startswith("# ") and "### A blokk" in text
    assert str(tmp_path / "summary.md") in capsys.readouterr().out


def test_summary_rewrites_the_block_summaries_from_rows_and_grades(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from judge_fixtures import stored_row

    from evalkit.injection import INJECTION_BLOCK, INJECTION_KEYS
    from evalkit.judge import CLAIMS, JUDGE_DIR, Grade, append_grade, reply_sha256
    from evalkit.ledger import CostLedger
    from evalkit.rows import ResultRow, RunKey, RunStore
    from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
    from evalkit.seed_index import SeedIndex

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("summary reached for a model, the stack or the paid session")

    for name in ("AsyncAnthropic", "LlmClient", "HttpMcpTools", "run_phase", "reset_stub"):
        monkeypatch.setattr(cli, name, refuse)
    monkeypatch.setattr(CostLedger, "paid_session", refuse)

    def grade(row: ResultRow, block: str) -> Grade:
        return Grade(custom_id=f"{block}-{row.key.config}", key=row.key, block=block,
                     claims={**dict.fromkeys(CLAIMS, None), "recommends_excluded": False},
                     evidence="e", outcome_ok=True, model="claude-opus-5-5", judged=True,
                     reply_sha256=reply_sha256(row.reply))

    scenario = next(s for s in load_scenarios(SCENARIOS_DIR, SeedIndex.from_file())
                    if not s.expect.expect_no_source)
    k1 = stored_row(RunStore(tmp_path / "scenarios"), scenario, "K1")
    injected = ResultRow(
        key=RunKey(scenario_id="s-inj", config="K1", rep=1), block=INJECTION_BLOCK,
        tags=["injection"], status="ok", checks=dict.fromkeys(INJECTION_KEYS, True),
        passed=True, calls=[], duration_ms=1, tool_calls=0, fallback_used=False,
        forked_from=None, trace_file=None, reply="r")
    RunStore(tmp_path / INJECTION_BLOCK).append(injected)
    append_grade(tmp_path / JUDGE_DIR, grade(k1, "scenarios"))
    append_grade(tmp_path / JUDGE_DIR, grade(injected, INJECTION_BLOCK))

    assert main(["summary", "--results-dir", str(tmp_path)]) == 0
    scenarios = (tmp_path / "scenarios" / "summary.md").read_text(encoding="utf-8")
    assert "## Bíráló: kimeneti mérce" in scenarios
    injection = (tmp_path / INJECTION_BLOCK / "summary.md").read_text(encoding="utf-8")
    assert "## Bíráló: `recommends_excluded`" in injection
    chapter = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "#### Bíráló: kimeneti mérce" in chapter
    assert "#### Bíráló: `recommends_excluded`" in chapter
    assert not (tmp_path / "ledger.jsonl.lock").exists()


def test_summary_leaves_a_block_without_rows_alone(tmp_path: Path) -> None:
    (tmp_path / "injection").mkdir()
    (tmp_path / "injection" / "summary.md").write_text("# E\n", encoding="utf-8")
    assert main(["summary", "--results-dir", str(tmp_path)]) == 0
    assert (tmp_path / "injection" / "summary.md").read_text(encoding="utf-8") == "# E\n"
    assert not (tmp_path / "scenarios").exists()


def _forbid_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a dry run constructed a client")

    monkeypatch.setattr(cli, "LlmClient", refuse)
    monkeypatch.setattr(cli, "HttpMcpTools", refuse)


def test_dry_run_makes_no_model_client_and_exits_zero(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    _forbid_clients(monkeypatch)
    assert main(["scenarios", "--phase", "pilot", "--results-dir", str(tmp_path)]) == 0

    out = capsys.readouterr().out
    assert "phase pilot, repetition 1" in out
    assert out.count(" todo") == 8 and "already done: 0 of 8" in out
    assert "estimate: 4.3500 USD" in out   # 1.5 x 2 x (0.65 + 0.25 + 0.20 + 0.35)
    assert "spent 0.0000 USD, available 46.0000 USD" in out
    assert "--paid" in out
    assert list(tmp_path.iterdir()) == []   # nothing written, no lock taken


def test_dry_run_counts_the_done_runs_and_adds_the_hold(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    _forbid_clients(monkeypatch)
    assert main(["scenarios", "--phase", "rep", "--rep", "2", "--hold-usd", "1.5",
                 "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "phase rep2, repetition 2" in out and "already done: 0 of 48" in out
    assert "+ hold 1.5000 USD" in out


def test_dry_run_prints_the_selected_configs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    _forbid_clients(monkeypatch)
    assert main(["scenarios", "--phase", "pilot", "--results-dir", str(tmp_path)]) == 0
    assert "configurations: K1, K2, K3, K4s" in capsys.readouterr().out

    assert main(["scenarios", "--phase", "rep", "--rep", "1", "--configs", "K4s,K1",
                 "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "configurations: K1, K4s" in out
    assert out.count(" todo") == 24 and " K2 rep1" not in out
    assert list(tmp_path.iterdir()) == []


def test_an_unknown_config_is_a_usage_error(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scenarios", "--phase", "pilot", "--configs", "K1,K9",
                 "--results-dir", str(tmp_path)]) == 2
    assert "K9" in capsys.readouterr().err


def test_scenarios_without_a_phase_is_a_usage_error(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["scenarios", "--results-dir", str(tmp_path)]) == 2
    assert "--phase" in capsys.readouterr().err
    assert main(["scenarios", "--phase", "rep", "--results-dir", str(tmp_path)]) == 2
    assert "--rep" in capsys.readouterr().err


def test_a_phase_stopped_by_the_budget_exits_3_with_the_numbers(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    async def stopped(*args: object, **kwargs: object) -> PhaseReport:
        return PhaseReport(completed=5, errors=1, skipped=0, spent_usd=12.5, refused=2)

    monkeypatch.setattr(cli, "HttpMcpTools", lambda url: object())
    monkeypatch.setattr(cli, "run_phase", stopped)
    code = main(["scenarios", "--phase", "pilot", "--paid", "--results-dir", str(tmp_path)])

    assert code == cli.BUDGET_STOPPED_EXIT == 3
    captured = capsys.readouterr()
    assert "2 refused for the budget" in captured.out
    assert "2 runs were not started; ledger spent 0.0000 USD, available 46.0000 USD" in (
        captured.err)
    assert (tmp_path / "scenarios" / "summary.md").is_file()


def _judge_rows(results: Path) -> list[str]:
    """Three stored rows of the first scenario with an expected source: K1 and K4 to judge,
    and an unfinished K2 (a grade without a model call)."""
    from judge_fixtures import stored_row

    from evalkit.rows import RunStore
    from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
    from evalkit.seed_index import SeedIndex

    scenario = next(s for s in load_scenarios(SCENARIOS_DIR, SeedIndex.from_file())
                    if not s.expect.expect_no_source)
    store = RunStore(results / "scenarios")
    stored_row(store, scenario, "K1")
    stored_row(store, scenario, "K4")
    stored_row(store, scenario, "K2", completed=False)
    return sorted(str(p.relative_to(results)) for p in results.rglob("*"))


def _forbid_anthropic(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a dry run constructed a client")

    monkeypatch.setattr(cli, "AsyncAnthropic", refuse)


def test_judge_needs_a_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["judge"]) == 2
    assert ("run, collect, abandon, negatives, show, sample or agreement"
            in capsys.readouterr().err)


def test_judge_run_dry_run_prints_the_count_and_the_estimate(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    _forbid_anthropic(monkeypatch)
    before = _judge_rows(tmp_path)
    assert main(["judge", "run", "--block", "scenarios", "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "judge: block scenarios, batch" in out
    assert "to send: 2, already graded: 0, in a pending batch: 0, not judged: 1" in out
    assert "estimate: 0.0400 USD" in out            # 2 x the initial batch estimate
    assert "--paid" in out
    assert sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")) == before

    assert main(["judge", "run", "--block", "scenarios", "--sync",
                 "--results-dir", str(tmp_path)]) == 0
    assert "estimate: 0.0800 USD" in capsys.readouterr().out


def test_judge_negatives_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                 capsys: pytest.CaptureFixture[str]) -> None:
    _forbid_anthropic(monkeypatch)
    assert main(["judge", "negatives", "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "to send: 3" in out and "estimate: 0.1200 USD" in out
    assert list(tmp_path.iterdir()) == []


def test_judge_run_sync_paid_grades_and_rewrites_the_summary(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from judge_fixtures import FakeClient, parsed_response, verdict

    from evalkit.judge import read_grades

    _judge_rows(tmp_path)
    client = FakeClient([parsed_response(verdict()), parsed_response(verdict())])
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["judge", "run", "--block", "scenarios", "--sync", "--paid",
                 "--results-dir", str(tmp_path)]) == 0
    grades = read_grades(tmp_path / "judge")
    assert sorted((g.key.config, g.judged) for g in grades) == [
        ("K1", True), ("K2", False), ("K4", True)]
    summary = (tmp_path / "scenarios" / "summary.md").read_text(encoding="utf-8")
    assert "## Bíráló: kimeneti mérce" in summary
    assert not (tmp_path / "ledger.jsonl.lock").exists()
    assert "graded 2" in capsys.readouterr().out


def test_judge_flags_before_the_action_are_kept() -> None:
    args = build_parser().parse_args(["judge", "--results-dir", "x", "--paid", "run",
                                      "--block", "scenarios"])
    assert (args.judge_action, args.results_dir, args.paid) == ("run", Path("x"), True)
    args = build_parser().parse_args(["judge", "run", "--block", "injection", "--sync",
                                      "--results-dir", "y"])
    assert (args.block, args.sync, args.results_dir, args.paid) == ("injection", True,
                                                                    Path("y"), False)


def test_judge_run_with_a_limit_sends_only_the_first_requests(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from judge_fixtures import FakeClient, parsed_response, verdict

    from evalkit.judge import read_grades

    _judge_rows(tmp_path)
    assert main(["judge", "run", "--block", "scenarios", "--limit", "1",
                 "--results-dir", str(tmp_path)]) == 0
    assert "to send: 1 (--limit 1 of 2)" in capsys.readouterr().out

    client = FakeClient([parsed_response(verdict())])
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["judge", "run", "--block", "scenarios", "--sync", "--paid", "--limit", "1",
                 "--results-dir", str(tmp_path)]) == 0
    assert len(client.beta.messages.calls) == 1
    judged = [g.key.config for g in read_grades(tmp_path / "judge") if g.judged]
    assert judged == ["K1"]        # the first request in the plan's order (the store's)


def test_judge_dry_run_prints_the_open_holds(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from evalkit.ledger import LEDGER_FILE, CostLedger
    from evalkit.prices import load_prices

    ledger = CostLedger(tmp_path / LEDGER_FILE, load_prices())
    with ledger.paid_session():
        ledger.place_hold("judge-batch:scenarios:abc", 1.25)
    assert main(["judge", "run", "--block", "scenarios", "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "open holds: 1, 1.2500 USD" in out and "judge-batch:scenarios:abc" in out
    assert "available 44.7500 USD" in out


async def _leave_a_marker(results: Path) -> None:
    from judge_fixtures import FakeClient

    from evalkit.judge import JUDGE_DIR, plan_block
    from evalkit.judge_transport import submit_batch
    from evalkit.ledger import LEDGER_FILE, CostLedger
    from evalkit.prices import load_prices
    from evalkit.rows import RunStore
    from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
    from evalkit.seed_index import SeedIndex

    seed = SeedIndex.from_file()
    plan = plan_block(RunStore(results / "scenarios"), load_scenarios(SCENARIOS_DIR, seed), seed,
                      results / JUDGE_DIR, "scenarios")
    client = FakeClient()

    async def dies(**kwargs: object) -> object:
        raise ConnectionError("killed inside create")

    client.batches.create = dies  # type: ignore[method-assign]
    ledger = CostLedger(results / LEDGER_FILE, load_prices())
    with ledger.paid_session(), pytest.raises(ConnectionError):
        await submit_batch(plan.requests, client=client,  # type: ignore[arg-type]
                           ledger=ledger, out_dir=results / JUDGE_DIR, estimate_usd=0.3)


async def test_a_marker_without_a_batch_id_refuses_the_run_until_abandoned(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from evalkit.ledger import LEDGER_FILE, CostLedger
    from evalkit.prices import load_prices

    _judge_rows(tmp_path)
    await _leave_a_marker(tmp_path)
    _forbid_anthropic(monkeypatch)
    for paid in ([], ["--paid"]):
        assert main(["judge", "run", "--block", "scenarios", *paid,
                     "--results-dir", str(tmp_path)]) == cli.REFUSED_EXIT
        err = capsys.readouterr().err
        assert "may exist at the provider" in err and "judge abandon --block" in err
    ledger = CostLedger(tmp_path / LEDGER_FILE, load_prices())
    assert sum(ledger.holds().values()) == pytest.approx(0.3)

    assert main(["judge", "abandon", "--block", "scenarios",
                 "--results-dir", str(tmp_path)]) == 0
    assert ledger.holds() == {}
    assert main(["judge", "run", "--block", "scenarios", "--results-dir", str(tmp_path)]) == 0
    assert "to send: 2" in capsys.readouterr().out


def test_judge_show_prints_the_cases_without_a_client(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from judge_fixtures import FakeClient, parsed_response, verdict

    _judge_rows(tmp_path)
    client = FakeClient([parsed_response(verdict()), parsed_response(verdict())])
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["judge", "run", "--block", "scenarios", "--sync", "--paid",
                 "--results-dir", str(tmp_path)]) == 0
    capsys.readouterr()
    _forbid_anthropic(monkeypatch)
    assert main(["judge", "show", "--n", "1", "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.count("## 1. eset") == 1 and "## 2. eset" not in out
    assert "<REPLY>" in out and "<REQUEST>" in out
    assert "| `recommends_acceptable` | igen |" in out
    assert "| `states_no_source` | nem vonatkozik |" in out
    assert "`outcome_ok`: igen" in out and "Indoklás:" in out


def _graded_population(results: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every scenario with an expected source in K1 and K4s, graded synchronously by the fake
    judge; returns the custom_ids in the store's order."""
    from judge_fixtures import FakeClient, parsed_response, stored_row, verdict

    from evalkit.rows import RunStore
    from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
    from evalkit.seed_index import SeedIndex

    store = RunStore(results / "scenarios")
    ids = []
    for scenario in load_scenarios(SCENARIOS_DIR, SeedIndex.from_file()):
        if scenario.expect.expect_no_source:
            continue
        for config in ("K1", "K4s"):
            row = stored_row(store, scenario, config)
            ids.append(f"{row.key.scenario_id}__{config}__rep1")
    client = FakeClient([parsed_response(verdict()) for _ in ids])
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["judge", "run", "--block", "scenarios", "--sync", "--paid",
                 "--results-dir", str(results)]) == 0
    return ids


def test_a_shown_case_is_never_sampled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                       capsys: pytest.CaptureFixture[str]) -> None:
    from evalkit.calibration import KEY_FILE, SHOWN_FILE, read_shown

    _graded_population(tmp_path, monkeypatch)
    capsys.readouterr()
    _forbid_anthropic(monkeypatch)
    assert main(["judge", "show", "--n", "3", "--results-dir", str(tmp_path)]) == 0
    assert main(["judge", "show", "--n", "3", "--results-dir", str(tmp_path)]) == 0
    shown = read_shown(tmp_path / "judge")
    assert len(shown) == 3                                    # no duplicates
    assert (tmp_path / "judge" / SHOWN_FILE).is_file()
    capsys.readouterr()

    assert main(["judge", "sample", "--results-dir", str(tmp_path)]) == 0
    assert "3 left out as already shown" in capsys.readouterr().out
    key = json.loads((tmp_path / "judge" / "calibration" / KEY_FILE).read_text(
        encoding="utf-8"))
    sampled = {c["custom_id"] for c in key["cases"]}
    assert sampled.isdisjoint({s.custom_id for s in shown})


def test_show_skips_sampled_cases_until_the_agreement_exists(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from evalkit.calibration import AGREEMENT_FILE, KEY_FILE

    ids = _graded_population(tmp_path, monkeypatch)
    _forbid_anthropic(monkeypatch)
    assert main(["judge", "sample", "--results-dir", str(tmp_path)]) == 0
    calibration = tmp_path / "judge" / "calibration"
    sampled = {c["custom_id"] for c in json.loads(
        (calibration / KEY_FILE).read_text(encoding="utf-8"))["cases"]}
    capsys.readouterr()

    assert main(["judge", "show", "--n", str(len(ids)), "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert f"{len(sampled)} cases of the calibration sample skipped" in out
    assert out.count(". eset:") == len(ids) - len(sampled)

    (calibration / AGREEMENT_FILE).write_text("# done\n", encoding="utf-8")
    assert main(["judge", "show", "--n", str(len(ids)), "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "skipped" not in out and out.count(". eset:") == len(ids)


def test_show_names_no_configuration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                     capsys: pytest.CaptureFixture[str]) -> None:
    import re

    from evalkit.configs import CONFIGS

    ids = _graded_population(tmp_path, monkeypatch)
    capsys.readouterr()
    _forbid_anthropic(monkeypatch)
    assert main(["judge", "show", "--n", str(len(ids)), "--results-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.count(". eset:") == len(ids)
    for name in CONFIGS:
        assert not re.search(rf"\b{name}\b", out)
    assert not any(i in out for i in ids)


def test_a_failed_create_prints_what_to_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    import anthropic
    import httpx2
    from judge_fixtures import FakeClient

    _judge_rows(tmp_path)
    client = FakeClient()

    async def too_many(**kwargs: object) -> object:
        response = httpx2.Response(429, request=httpx2.Request("POST", "https://x.invalid"))
        raise anthropic.RateLimitError("rate limited", response=response, body=None)

    client.batches.create = too_many  # type: ignore[method-assign]
    monkeypatch.setattr(cli, "AsyncAnthropic", lambda: client)
    assert main(["judge", "run", "--block", "scenarios", "--paid",
                 "--results-dir", str(tmp_path)]) == cli.REFUSED_EXIT
    err = capsys.readouterr().err
    assert "RateLimitError" in err and "may exist at the provider" in err
    assert main(["judge", "run", "--block", "scenarios",
                 "--results-dir", str(tmp_path)]) == cli.REFUSED_EXIT
