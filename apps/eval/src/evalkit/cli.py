"""The `thesis-eval` command line."""

import argparse
import asyncio
import sys
from pathlib import Path

from orchestrator.llm import LlmClient, StageModels
from orchestrator.mcp_client import HttpMcpTools

from evalkit import APP_DIR
from evalkit.formal import run_formal
from evalkit.inputs import INPUTS_FILE, render_inputs
from evalkit.ledger import DEFAULT_BUDGET_USD, LEDGER_FILE, BudgetExceeded, CostLedger, LedgerLocked
from evalkit.preflight import PreflightError
from evalkit.prices import load_prices
from evalkit.report import SUMMARY_FILE
from evalkit.rows import RunStore
from evalkit.scenario_eval import (
    ESTIMATE_FACTOR,
    Phase,
    estimate,
    phase_keys,
    pilot_phase,
    rep_phase,
    run_phase,
)
from evalkit.scenario_summary import scenario_summary
from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
from evalkit.seed_index import SeedIndex
from evalkit.validator_eval import run_validator_eval

# Subcommand name -> one-line help. Each, except `formal`, `validator`, `inputs` and
# `scenarios`, is a stub until its block exists.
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
USAGE_EXIT = 2
REFUSED_EXIT = 1
# Some runs of the phase were not started: the rest of the budget did not cover them.
BUDGET_STOPPED_EXIT = 3

# The local stack of the measurement.
DEFAULT_MCP_URL = "http://localhost:4000/mcp"
DEFAULT_STUB_URL = "http://localhost:8200/v1"
DEFAULT_VALIDATOR_URL = "http://localhost:8100"
SCENARIOS_BLOCK = "scenarios"


def _add_scenarios_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--phase", choices=["pilot", "rep"],
                        help="pilot (two scenarios, repetition 1) or rep (every scenario)")
    parser.add_argument("--rep", type=int, help="the repetition of --phase rep (from 1)")
    parser.add_argument("--hold-usd", type=float, default=0.0,
                        help="budget kept free for later blocks on top of the estimate "
                             "(default %(default)s)")
    parser.add_argument("--concurrency", type=int, default=2,
                        help="runs in flight at once (default %(default)s)")
    parser.add_argument("--timeout-s", type=float, default=600.0,
                        help="hard time limit of one run (default %(default)s)")
    parser.add_argument("--mcp-url", default=DEFAULT_MCP_URL, help="default %(default)s")
    parser.add_argument("--stub-url", default=DEFAULT_STUB_URL,
                        help="the catalogue stub's API base (default %(default)s)")
    parser.add_argument("--validator-url", default=DEFAULT_VALIDATOR_URL,
                        help="default %(default)s")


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
        sub = commands.add_parser(name, parents=[shared], help=help_text)
        if name == "scenarios":
            _add_scenarios_options(sub)
    return parser


def _print_plan(phase: Phase, store: RunStore, ledger: CostLedger, hold_usd: float) -> None:
    done = store.done()
    keys = phase_keys(phase)
    needed = estimate(phase, ledger, done, block=SCENARIOS_BLOCK)
    print(f"scenarios: phase {phase.name}, repetition {phase.rep}, end-state check on K1: "
          f"{'yes' if phase.end_state else 'no'}")
    print(f"runs ({len(keys)}):")
    for key in keys:
        print(f"  {key.scenario_id} {key.config} rep{key.rep} "
              f"{'done' if key in done else 'todo'}")
    print(f"already done: {sum(key in done for key in keys)} of {len(keys)}")
    print(f"estimate: {needed:.4f} USD ({ESTIMATE_FACTOR:g} x the dearest recorded run of each "
          f"configuration, or of its initial estimate) + hold {hold_usd:.4f} USD")
    print(f"ledger: spent {ledger.spent():.4f} USD, available {ledger.available():.4f} USD "
          f"(budget {ledger.budget_usd:.2f}, reserve {ledger.reserve_usd:.2f})")


def _make_llm(models: StageModels) -> LlmClient:
    # As the orchestrator builds it (`orchestrator.main.get_llm`): AsyncAnthropic takes the API
    # key from the environment, which the orchestrator package's import loads (load_dotenv).
    return LlmClient(models=models)


def run_scenarios(args: argparse.Namespace) -> int:
    if args.phase is None:
        print("scenarios: --phase pilot|rep is required", file=sys.stderr)
        return USAGE_EXIT
    if args.phase == "rep" and args.rep is None:
        print("scenarios: --phase rep needs --rep N", file=sys.stderr)
        return USAGE_EXIT
    if args.phase == "pilot" and args.rep not in (None, 1):
        print("scenarios: the pilot is repetition 1", file=sys.stderr)
        return USAGE_EXIT
    seed = SeedIndex.from_file()
    scenarios = load_scenarios(SCENARIOS_DIR, seed)
    phase = pilot_phase(scenarios) if args.phase == "pilot" else rep_phase(scenarios, args.rep)
    store = RunStore(args.results_dir / SCENARIOS_BLOCK)
    ledger = CostLedger(args.results_dir / LEDGER_FILE, load_prices(), budget_usd=args.budget_usd)
    _print_plan(phase, store, ledger, args.hold_usd)
    if not args.paid:
        print("dry run: no model was called; add --paid to run the phase")
        return 0
    try:
        report = asyncio.run(run_phase(
            phase, scenarios=scenarios, store=store, ledger=ledger,
            mcp=HttpMcpTools(args.mcp_url), seed=seed, llm_factory=_make_llm,
            stub_url=args.stub_url, validator_url=args.validator_url, block=SCENARIOS_BLOCK,
            hold_usd=args.hold_usd, concurrency=args.concurrency, timeout_s=args.timeout_s))
    except (BudgetExceeded, LedgerLocked, PreflightError) as exc:
        print(f"scenarios: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    store.directory.mkdir(parents=True, exist_ok=True)
    (store.directory / SUMMARY_FILE).write_text(scenario_summary(store, scenarios),
                                                encoding="utf-8", newline="\n")
    print(f"scenarios: {report.completed} rows, {report.errors} error rows, {report.skipped} "
          f"already done, {report.refused} refused for the budget, {report.spent_usd:.4f} USD "
          f"spent; ledger total {ledger.spent():.4f} USD")
    if report.refused:
        print(f"scenarios: stopped by the budget: {report.refused} runs were not started; "
              f"ledger spent {ledger.spent():.4f} USD, available {ledger.available():.4f} USD",
              file=sys.stderr)
        return BUDGET_STOPPED_EXIT
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "formal":
        return run_formal(args.results_dir / "formal")
    if args.command == "validator":
        return asyncio.run(run_validator_eval(args.results_dir / "validator"))
    if args.command == "inputs":
        render_inputs(args.results_dir / INPUTS_FILE)
        return 0
    if args.command == "scenarios":
        return run_scenarios(args)
    print(f"{args.command}: not implemented", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT
