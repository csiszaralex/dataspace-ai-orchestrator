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


@pytest.mark.parametrize("name", NAMES)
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


@pytest.mark.parametrize(
    "name", [n for n in NAMES if n not in ("formal", "validator", "inputs", "scenarios")])
def test_a_stub_subcommand_exits_2(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([name]) == 2
    assert "not implemented" in capsys.readouterr().err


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
    assert "estimate: 4.5000 USD" in out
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
