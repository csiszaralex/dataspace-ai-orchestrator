from pathlib import Path

import pytest

from evalkit import APP_DIR
from evalkit.cli import SUBCOMMANDS, build_parser, main
from evalkit.ledger import DEFAULT_BUDGET_USD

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


@pytest.mark.parametrize("name", [n for n in NAMES if n not in ("formal", "validator", "inputs")])
def test_a_stub_subcommand_exits_2(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([name]) == 2
    assert "not implemented" in capsys.readouterr().err


def test_a_missing_subcommand_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as raised:
        main([])
    assert raised.value.code == 2
