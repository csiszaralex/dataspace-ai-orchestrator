"""The `thesis-eval` command line."""

import argparse
import sys
from pathlib import Path

from evalkit import APP_DIR
from evalkit.formal import run_formal
from evalkit.ledger import DEFAULT_BUDGET_USD

# Subcommand name -> one-line help. Each, except `formal`, is a stub until its block exists.
SUBCOMMANDS: dict[str, str] = {
    "formal": "formal measurement block",
    "validator": "validator measurement block",
    "ai-layer": "AI-layer measurement block",
    "scenarios": "scenario runs of the configurations",
    "judge": "judge grading",
    "gates": "gates measurement block",
    "injection": "prompt-injection runs",
    "inputs": "render the measurement inputs",
    "summary": "summary tables",
}

NOT_IMPLEMENTED_EXIT = 2


def build_parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--paid", action="store_true", help="allow model calls (without it nothing is paid)"
    )
    shared.add_argument(
        "--budget-usd", type=float, default=DEFAULT_BUDGET_USD,
        help=f"budget of all model calls together (default {DEFAULT_BUDGET_USD:g})",
    )
    shared.add_argument(
        "--results-dir", type=Path, default=APP_DIR / "results",
        help="results root (default: results/ in the app directory)",
    )
    parser = argparse.ArgumentParser(prog="thesis-eval", description="Thesis evaluation harness")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    for name, help_text in SUBCOMMANDS.items():
        commands.add_parser(name, parents=[shared], help=help_text)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "formal":
        return run_formal(args.results_dir / "formal")
    print(f"{args.command}: not implemented", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT
