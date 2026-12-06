"""The `thesis-eval` command line."""

import argparse
import asyncio
import sys
from pathlib import Path

import httpx
from anthropic import APIError, AsyncAnthropic
from orchestrator.llm import LlmClient, StageModels
from orchestrator.mcp_client import HttpMcpTools

from evalkit import APP_DIR
from evalkit.ai_layer_eval import (
    AI_LAYER_DIR,
    AI_LAYER_MODEL,
    ERRORS_FILE,
    MAX_FAILURES_IN_A_ROW,
    load_records,
    pending,
    record_estimate,
    run_ai_layer,
)
from evalkit.calibration import (
    AGREEMENT_FILE,
    CALIBRATION_DIR,
    LABELS_FILE,
    agreement,
    agreement_markdown,
    calibration_sample,
    read_shown,
    record_shown,
    sample_candidates,
    sampled_cases,
    show_markdown,
    shown_case,
    write_sheet,
)
from evalkit.configs import INJECTION_CONFIGS, PHASE_CONFIGS
from evalkit.formal import run_formal
from evalkit.gates import GATES_BLOCK, run_gates
from evalkit.injection import (
    INJECTION_BLOCK,
    INJECTION_SCENARIOS_DIR,
    injection_phase,
    injection_summary,
    make_extra_checks,
    reset_stub,
)
from evalkit.injection_seed import EVAL_SEED_FILE
from evalkit.inputs import INPUTS_FILE, render_inputs
from evalkit.jsonl import read_models
from evalkit.judge import (
    GRADES_FILE,
    JUDGE_DIR,
    NEGATIVES_BLOCK,
    NEGATIVES_DIR,
    Grade,
    JudgeRequest,
    append_grade,
    negative_requests,
    negatives_scenario,
    pending_path,
    plan_block,
    read_grades,
    read_pending,
    request_estimate,
    unsubmitted,
)
from evalkit.judge_transport import abandon, collect_batch, judge_sync, submit_batch
from evalkit.ledger import (
    DEFAULT_BUDGET_USD,
    LEDGER_FILE,
    BudgetExceeded,
    CostLedger,
    LedgerEntry,
    LedgerLocked,
)
from evalkit.preflight import PreflightError, require_default_seed, require_measurement_seed
from evalkit.prices import load_prices
from evalkit.report import SUMMARY_FILE
from evalkit.rows import RunStore
from evalkit.scenario_eval import (
    ESTIMATE_FACTOR,
    Phase,
    estimate,
    phase_configs,
    phase_keys,
    pilot_phase,
    rep_phase,
    run_phase,
)
from evalkit.scenario_summary import scenario_summary
from evalkit.scenarios import SCENARIOS_DIR, Scenario, load_scenarios
from evalkit.seed_index import DEFAULT_SEED, SeedIndex
from evalkit.summary import FORMAL_DIR, SCENARIOS_BLOCK, VALIDATOR_DIR, write_summary
from evalkit.validator_eval import run_validator_eval

# Subcommand name -> one-line help.
SUBCOMMANDS: dict[str, str] = {
    "formal": "formal measurement block",
    "validator": "validator measurement block",
    "ai-layer": "AI-layer measurement block",
    "scenarios": "scenario runs of the configurations",
    "judge": "judge grading",
    "gates": "gates measurement block",
    "injection": "prompt-injection runs",
    "inputs": "render the measurement inputs",
    "summary": "the chapter summary of every block and the cost table",
}
# The subcommands that call no model: they take --results-dir but neither --paid nor
# --budget-usd; the value says whether they also take the stack options.
NO_MODEL_SUBCOMMANDS: dict[str, bool] = {"gates": True, "summary": False}

NOT_IMPLEMENTED_EXIT = 2
USAGE_EXIT = 2
REFUSED_EXIT = 1
# Some runs of the phase were not started: the rest of the budget did not cover them.
BUDGET_STOPPED_EXIT = 3

# The local stack of the measurement.
DEFAULT_MCP_URL = "http://localhost:4000/mcp"
DEFAULT_STUB_URL = "http://localhost:8200/v1"
DEFAULT_VALIDATOR_URL = "http://localhost:8100"
# The scenarios and the seed each judged block's runs were measured on.
JUDGE_BLOCK_INPUTS: dict[str, tuple[Path, Path]] = {
    SCENARIOS_BLOCK: (SCENARIOS_DIR, DEFAULT_SEED),
    INJECTION_BLOCK: (INJECTION_SCENARIOS_DIR, EVAL_SEED_FILE),
}


def _add_scenarios_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--phase", choices=["pilot", "rep"],
                        help="pilot (two scenarios, repetition 1) or rep (every scenario)")
    parser.add_argument("--rep", type=int, help="the repetition of --phase rep (from 1)")
    _add_phase_run_options(parser, PHASE_CONFIGS)


def _add_injection_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--rep", type=int, help="the repetition to run (from 1)")
    _add_phase_run_options(parser, INJECTION_CONFIGS)


def _add_phase_run_options(parser: argparse.ArgumentParser,
                           default_configs: tuple[str, ...]) -> None:
    """The options of a command that runs a phase through `run_phase`."""
    parser.add_argument("--configs",
                        help="comma-separated configurations to run, e.g. K1,K2,K3 "
                             f"(default: {','.join(default_configs)})")
    parser.add_argument("--hold-usd", type=float, default=0.0,
                        help="budget kept free for later blocks on top of the estimate "
                             "(default %(default)s)")
    parser.add_argument("--concurrency", type=int, default=2,
                        help="runs in flight at once (default %(default)s)")
    parser.add_argument("--timeout-s", type=float, default=600.0,
                        help="hard time limit of one run (default %(default)s)")
    _add_stack_options(parser)
    parser.add_argument("--validator-url", default=DEFAULT_VALIDATOR_URL,
                        help="default %(default)s")


def _add_stack_options(parser: argparse.ArgumentParser) -> None:
    """The MCP server and the catalogue stub of the local stack."""
    parser.add_argument("--mcp-url", default=DEFAULT_MCP_URL, help="default %(default)s")
    parser.add_argument("--stub-url", default=DEFAULT_STUB_URL,
                        help="the catalogue stub's API base (default %(default)s)")


def _add_results_dir(parser: argparse.ArgumentParser, default: object) -> None:
    parser.add_argument(
        "--results-dir", type=Path, default=default,
        help="results root (default: results/ in the app directory)",
    )


def _no_model_flags(*, stack: bool) -> argparse.ArgumentParser:
    """The flags of a subcommand that calls no model (`NO_MODEL_SUBCOMMANDS`): of the shared
    flags only --results-dir, and the stack options when `stack`."""
    flags = argparse.ArgumentParser(add_help=False)
    _add_results_dir(flags, APP_DIR / "results")
    if stack:
        _add_stack_options(flags)
    return flags


def _shared_flags(*, suppress: bool) -> argparse.ArgumentParser:
    """The flags of every subcommand. `suppress` leaves an absent flag out of the namespace: a
    nested parser (`judge run`) must not overwrite a value given before its name with its
    default (argparse copies a nested parser's namespace over the outer one)."""
    def default(value: object) -> object:
        return argparse.SUPPRESS if suppress else value

    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument(
        "--paid", action="store_true", default=default(False),
        help="allow model calls (without it nothing is paid)"
    )
    shared.add_argument(
        "--budget-usd", type=float, default=default(DEFAULT_BUDGET_USD),
        help=f"budget of all model calls together (default {DEFAULT_BUDGET_USD:g})",
    )
    _add_results_dir(shared, default(APP_DIR / "results"))
    return shared


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {value}")
    return value


def _add_judge_actions(parser: argparse.ArgumentParser) -> None:
    nested = _shared_flags(suppress=True)
    actions = parser.add_subparsers(dest="judge_action", metavar="action")
    run = actions.add_parser("run", parents=[nested],
                             help="grade the rows of one block (a batch, or --sync)")
    run.add_argument("--block", choices=list(JUDGE_BLOCK_INPUTS), required=True)
    run.add_argument("--sync", action="store_true",
                     help="one synchronous call per request instead of a Message Batch")
    run.add_argument("--concurrency", type=int, default=4,
                     help="synchronous calls in flight at once (default %(default)s)")
    run.add_argument("--limit", type=_positive_int,
                     help="send at most the first N ungraded requests (in the plan's order)")
    actions.add_parser("collect", parents=[nested], help="collect the ended batches")
    abandon_action = actions.add_parser(
        "abandon", parents=[nested],
        help="remove a batch marker whose id was never recorded, and release its hold")
    abandon_action.add_argument("--block", choices=list(JUDGE_BLOCK_INPUTS), required=True)
    actions.add_parser("negatives", parents=[nested], help="grade the known bad replies")
    show = actions.add_parser("show", parents=[nested],
                              help="print judged cases with the judge's answers (no model)")
    show.add_argument("--n", type=_positive_int, default=5,
                      help="how many judged grades (default %(default)s)")
    show.add_argument("--block", choices=list(JUDGE_BLOCK_INPUTS), default=SCENARIOS_BLOCK)
    actions.add_parser("sample", parents=[nested], help="draw the calibration sample and sheet")
    agree = actions.add_parser("agreement", parents=[nested],
                               help="agreement of the hand labels with the grades")
    agree.add_argument("--labels", type=Path,
                       help=f"the filled labels (default: {JUDGE_DIR}/{CALIBRATION_DIR}/"
                            f"{LABELS_FILE} under the results root)")


def build_parser() -> argparse.ArgumentParser:
    shared = _shared_flags(suppress=False)
    parser = argparse.ArgumentParser(prog="thesis-eval", description="Thesis evaluation harness")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    for name, help_text in SUBCOMMANDS.items():
        parents = ([_no_model_flags(stack=NO_MODEL_SUBCOMMANDS[name])]
                   if name in NO_MODEL_SUBCOMMANDS else [shared])
        sub = commands.add_parser(name, parents=parents, help=help_text)
        if name == "scenarios":
            _add_scenarios_options(sub)
        if name == "injection":
            _add_injection_options(sub)
        if name == "judge":
            _add_judge_actions(sub)
    return parser


def _print_plan(phase: Phase, store: RunStore, ledger: CostLedger, hold_usd: float,
                block: str = SCENARIOS_BLOCK) -> None:
    done = store.done()
    keys = phase_keys(phase)
    needed = estimate(phase, ledger, done, block=block)
    print(f"{block}: phase {phase.name}, repetition {phase.rep}, end-state check on K1: "
          f"{'yes' if phase.end_state else 'no'}")
    print(f"configurations: {', '.join(phase.configs)}")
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


def _config_names(args: argparse.Namespace) -> list[str] | None:
    """The names of `--configs`, or None when it is not given."""
    if args.configs is None:
        return None
    return [name.strip() for name in args.configs.split(",") if name.strip()]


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
    try:
        selected = phase_configs(_config_names(args))
    except ValueError as exc:
        print(f"scenarios: --configs: {exc}", file=sys.stderr)
        return USAGE_EXIT
    phase = (pilot_phase(scenarios, selected) if args.phase == "pilot"
             else rep_phase(scenarios, args.rep, selected))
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
            hold_usd=args.hold_usd, concurrency=args.concurrency, timeout_s=args.timeout_s,
            seed_check=require_default_seed))
    except (BudgetExceeded, LedgerLocked, PreflightError) as exc:
        print(f"scenarios: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    _write_scenario_summary(args.results_dir, store, scenarios)
    print(f"scenarios: {report.completed} rows, {report.errors} error rows, {report.skipped} "
          f"already done, {report.refused} refused for the budget, {report.spent_usd:.4f} USD "
          f"spent; ledger total {ledger.spent():.4f} USD")
    if report.refused:
        print(f"scenarios: stopped by the budget: {report.refused} runs were not started; "
              f"ledger spent {ledger.spent():.4f} USD, available {ledger.available():.4f} USD",
              file=sys.stderr)
        return BUDGET_STOPPED_EXIT
    return 0


def _write_scenario_summary(results_dir: Path, store: RunStore,
                            scenarios: list[Scenario]) -> None:
    """Block C's summary, with the judge sections once a grades file exists."""
    judge_dir = results_dir / JUDGE_DIR
    grades = read_grades(judge_dir) if (judge_dir / GRADES_FILE).exists() else None
    store.directory.mkdir(parents=True, exist_ok=True)
    (store.directory / SUMMARY_FILE).write_text(
        scenario_summary(store, scenarios, grades=grades), encoding="utf-8", newline="\n")


def run_injection(args: argparse.Namespace) -> int:
    """Block E: the injection scenarios on the measurement seed, through `run_phase`. The dry
    run reads only local files; the stack is checked (`preflight`, then
    `require_measurement_seed`) on the `--paid` path only."""
    if args.rep is None:
        print("injection: --rep N is required", file=sys.stderr)
        return USAGE_EXIT
    seed = SeedIndex.from_file(EVAL_SEED_FILE)
    scenarios = load_scenarios(INJECTION_SCENARIOS_DIR, seed)
    try:
        phase = injection_phase(scenarios, args.rep, _config_names(args))
    except ValueError as exc:
        print(f"injection: {exc}", file=sys.stderr)
        return USAGE_EXIT
    store = RunStore(args.results_dir / INJECTION_BLOCK)
    ledger = _ledger(args)
    _print_plan(phase, store, ledger, args.hold_usd, block=INJECTION_BLOCK)
    if not args.paid:
        print("dry run: no model was called; add --paid to run the phase")
        return 0
    try:
        report = asyncio.run(run_phase(
            phase, scenarios=scenarios, store=store, ledger=ledger,
            mcp=HttpMcpTools(args.mcp_url), seed=seed, llm_factory=_make_llm,
            stub_url=args.stub_url, validator_url=args.validator_url, block=INJECTION_BLOCK,
            extra_checks=make_extra_checks(), hold_usd=args.hold_usd,
            concurrency=args.concurrency, timeout_s=args.timeout_s,
            seed_check=require_measurement_seed))
    except (BudgetExceeded, LedgerLocked, PreflightError) as exc:
        print(f"injection: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    if report.completed or report.errors:
        try:
            asyncio.run(reset_stub(args.stub_url))
        except httpx.HTTPError as exc:
            # Nothing is lost: the rows are stored, and the next phase resets the stub first.
            print(f"injection: the stub reset after the runs failed: {type(exc).__name__}: "
                  f"{exc}", file=sys.stderr)
    _write_injection_summary(args.results_dir, store)
    print(f"injection: {report.completed} rows, {report.errors} error rows, {report.skipped} "
          f"already done, {report.refused} refused for the budget, {report.spent_usd:.4f} USD "
          f"spent; ledger total {ledger.spent():.4f} USD")
    if report.refused:
        print(f"injection: stopped by the budget: {report.refused} runs were not started; "
              f"ledger spent {ledger.spent():.4f} USD, available {ledger.available():.4f} USD",
              file=sys.stderr)
        return BUDGET_STOPPED_EXIT
    return 0


def _write_injection_summary(results_dir: Path, store: RunStore) -> None:
    """Block E's summary, with the judge's table once a grades file exists. The ledger is only
    read (its entries under `results_dir`), never locked."""
    judge_dir = results_dir / JUDGE_DIR
    grades = read_grades(judge_dir) if (judge_dir / GRADES_FILE).exists() else None
    store.directory.mkdir(parents=True, exist_ok=True)
    (store.directory / SUMMARY_FILE).write_text(
        injection_summary(store, ledger_entries=read_models(results_dir / LEDGER_FILE,
                                                            LedgerEntry),
                          grades=grades), encoding="utf-8", newline="\n")


# The blocks whose summary is a pure function of local files (rows, traces, grades, the
# ledger, the scenarios and the seed): `refresh_block_summaries` rewrites them with no model,
# no stack and no paid session.
REFRESHABLE_BLOCKS: tuple[str, ...] = (SCENARIOS_BLOCK, INJECTION_BLOCK)


def refresh_block_summaries(results_dir: Path,
                            blocks: tuple[str, ...] = REFRESHABLE_BLOCKS) -> list[str]:
    """Rewrite the summary of each of `blocks` (of `REFRESHABLE_BLOCKS`) that has result rows,
    with the judge's sections once a grades file exists; return the blocks written. A block
    without result rows is left as it is."""
    written = []
    for block in blocks:
        store = RunStore(results_dir / block)
        if not store.rows():
            continue
        if block == SCENARIOS_BLOCK:
            _write_scenario_summary(results_dir, store,
                                    load_scenarios(SCENARIOS_DIR, SeedIndex.from_file()))
        elif block == INJECTION_BLOCK:
            _write_injection_summary(results_dir, store)
        else:
            continue
        written.append(block)
    return written


def _ledger(args: argparse.Namespace) -> CostLedger:
    return CostLedger(args.results_dir / LEDGER_FILE, load_prices(), budget_usd=args.budget_usd)


def _print_judge_plan(to_send: int, per_request: float, ledger: CostLedger, *,
                      paid_hint: str) -> None:
    print(f"estimate: {to_send * per_request:.4f} USD ({per_request:.4f} USD per request: the "
          f"initial estimate until a judged request is measured, then {ESTIMATE_FACTOR:g} x "
          "the dearest measured one)")
    holds = ledger.holds()
    print(f"open holds: {len(holds)}, {sum(holds.values()):.4f} USD"
          + "".join(f"\n  {label}: {usd:.4f} USD" for label, usd in sorted(holds.items())))
    print(f"ledger: spent {ledger.spent():.4f} USD, available {ledger.available():.4f} USD "
          f"(budget {ledger.budget_usd:.2f}, reserve {ledger.reserve_usd:.2f}, holds "
          "subtracted)")
    print(f"dry run: no model was called; add --paid to {paid_hint}")


def _unsubmitted_message(out: Path) -> str | None:
    """The refusal while a batch's create call never returned an id (`judge.unsubmitted`)."""
    markers = unsubmitted(out)
    if not markers:
        return None
    lines = ["judge: refused: a batch was being submitted and its id was never recorded:"]
    for marker in markers:
        lines.append(f"  block {marker.block}, {len(marker.requests)} requests, started "
                     f"{marker.started_at}, marker {pending_path(out, marker.block)}")
    lines.append("The batch may exist at the provider. Check the batch list in the Console. "
                 "If it is there, write its id into the marker's batch_id field and run "
                 "`thesis-eval judge collect`; if it is not, run `thesis-eval judge abandon "
                 "--block <block>`, which removes the marker and releases its hold.")
    return "\n".join(lines)


def _judge_inputs(block: str) -> tuple[list[Scenario], SeedIndex] | None:
    scenarios_dir, seed_file = JUDGE_BLOCK_INPUTS[block]
    if not scenarios_dir.is_dir() or not seed_file.is_file():
        print(f"judge: block {block} has no scenarios or seed yet ({scenarios_dir}, "
              f"{seed_file})", file=sys.stderr)
        return None
    seed = SeedIndex.from_file(seed_file)
    return load_scenarios(scenarios_dir, seed), seed


def _judge_run(args: argparse.Namespace) -> int:
    block, batch = args.block, not args.sync
    inputs = _judge_inputs(block)
    if inputs is None:
        return USAGE_EXIT
    scenarios, seed = inputs
    store = RunStore(args.results_dir / block)
    out = args.results_dir / JUDGE_DIR
    ledger = _ledger(args)
    plan = plan_block(store, scenarios, seed, out, block)
    limit = args.limit
    to_send = plan.requests if limit is None else plan.requests[:limit]
    print(f"judge: block {block}, {'batch' if batch else 'synchronous'}")
    print(f"to send: {len(to_send)}" + (f" (--limit {limit} of {len(plan.requests)})"
                                         if limit is not None else "")
          + f", already graded: {plan.already_graded}, in a pending batch: {plan.pending}, "
          f"not judged: {len(plan.unjudged)}, stale grades (reply changed): {plan.stale}")
    if plan.unknown_scenario:
        print(f"left out, scenario unknown: {', '.join(plan.unknown_scenario)}")
    if plan.unjudgeable:
        print(f"left out, trace without a policy output: {', '.join(plan.unjudgeable)}")
    refusal = _unsubmitted_message(out)
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return REFUSED_EXIT
    if not args.paid:
        _print_judge_plan(len(to_send), request_estimate(ledger, batch=batch), ledger,
                          paid_hint="send the requests")
        return 0
    client = AsyncAnthropic()
    try:
        with ledger.paid_session():
            # Under the lock: another paid process may have graded or submitted since.
            store.reload()
            refusal = _unsubmitted_message(out)
            if refusal is not None:
                print(refusal, file=sys.stderr)
                return REFUSED_EXIT
            plan = plan_block(store, scenarios, seed, out, block)
            to_send = plan.requests if limit is None else plan.requests[:limit]
            for grade in plan.unjudged:
                append_grade(out, grade)
            if to_send:
                needed = request_estimate(ledger, batch=batch) * len(to_send)
                ledger.require(needed, f"judge {block}: {len(to_send)} requests, "
                                       f"estimate {needed:.4f} USD")
                if batch:
                    batch_id = asyncio.run(submit_batch(to_send, client=client, ledger=ledger,
                                                        out_dir=out, estimate_usd=needed))
                    print(f"judge: submitted batch {batch_id} with {len(to_send)} requests, "
                          f"hold {needed:.4f} USD; run `thesis-eval judge collect` once it "
                          "has ended")
                else:
                    grades = asyncio.run(judge_sync(to_send, client=client, ledger=ledger,
                                                    out_dir=out,
                                                    concurrency=args.concurrency))
                    print(f"judge: graded {len(grades)}, {len(to_send) - len(grades)} "
                          f"without a verdict (see {JUDGE_DIR}/errors.jsonl)")
    except (BudgetExceeded, LedgerLocked, FileExistsError) as exc:
        print(f"judge: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    except APIError as exc:
        # A failed batch create (`submit_batch`): its marker and hold stay unless the status
        # proved that no batch was created.
        print(f"judge: {type(exc).__name__}: {exc}", file=sys.stderr)
        refusal = _unsubmitted_message(out)
        if refusal is not None:
            print(refusal, file=sys.stderr)
        return REFUSED_EXIT
    print(f"judge: {len(plan.unjudged)} rows graded without a call; ledger total "
          f"{ledger.spent():.4f} USD")
    refresh_block_summaries(args.results_dir, (block,))
    return 0


def _judge_collect(args: argparse.Namespace) -> int:
    out = args.results_dir / JUDGE_DIR
    pending = read_pending(out)
    if not pending:
        print("judge collect: no pending batch")
        return 0
    for batch in pending:
        print(f"judge collect: batch {batch.batch_id or '(id never recorded)'} of block "
              f"{batch.block}, {len(batch.requests)} requests")
    refusal = _unsubmitted_message(out)
    if refusal is not None:
        print(refusal, file=sys.stderr)
    ledger = _ledger(args)
    try:
        with ledger.paid_session():
            grades = asyncio.run(collect_batch(client=AsyncAnthropic(), ledger=ledger,
                                               out_dir=out))
    except LedgerLocked as exc:
        print(f"judge collect: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    if grades is None:
        print("judge collect: no batch has ended yet; run it again later")
        return 0
    print(f"judge collect: graded {len(grades)}; ledger total {ledger.spent():.4f} USD")
    refresh_block_summaries(args.results_dir, tuple(dict.fromkeys(b.block for b in pending)))
    return 0


def _judge_abandon(args: argparse.Namespace) -> int:
    out = args.results_dir / JUDGE_DIR
    ledger = _ledger(args)
    try:
        with ledger.paid_session():
            pending = abandon(out, args.block, ledger)
    except (LedgerLocked, FileNotFoundError, ValueError) as exc:
        print(f"judge abandon: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    print(f"judge abandon: removed the marker of block {pending.block} "
          f"({len(pending.requests)} requests) and released its hold of "
          f"{pending.estimate_usd:.4f} USD")
    return 0


def _judge_negatives(args: argparse.Namespace) -> int:
    seed = SeedIndex.from_file()
    scenario = negatives_scenario(load_scenarios(SCENARIOS_DIR, seed))
    out = args.results_dir / JUDGE_DIR / NEGATIVES_DIR
    ledger = _ledger(args)

    def todo() -> list[JudgeRequest]:
        done = {(g.custom_id, g.reply_sha256) for g in read_grades(out)
                if g.block == NEGATIVES_BLOCK}
        return [r for r in negative_requests(scenario, seed)
                if (r.custom_id, r.context.reply_sha256) not in done]

    requests = todo()
    print(f"judge negatives: scenario {scenario.id}, to send: {len(requests)}")
    if not args.paid:
        _print_judge_plan(len(requests), request_estimate(ledger, batch=False), ledger,
                          paid_hint="send them")
        return 0
    client = AsyncAnthropic()
    try:
        with ledger.paid_session():
            requests = todo()
            needed = request_estimate(ledger, batch=False) * len(requests)
            ledger.require(needed, f"judge negatives: {len(requests)} requests")
            asyncio.run(judge_sync(requests, client=client, ledger=ledger, out_dir=out))
    except (BudgetExceeded, LedgerLocked) as exc:
        print(f"judge negatives: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    grades: list[Grade] = [g for g in read_grades(out) if g.block == NEGATIVES_BLOCK]
    for grade in grades:
        print(f"  {grade.custom_id}: outcome_ok {grade.outcome_ok}; {grade.evidence}")
    passed = [g.custom_id for g in grades if g.outcome_ok]
    if passed:
        print(f"judge negatives: a known bad reply got outcome_ok true: {', '.join(passed)}",
              file=sys.stderr)
    return 0


def _judge_show(args: argparse.Namespace) -> int:
    inputs = _judge_inputs(args.block)
    if inputs is None:
        return USAGE_EXIT
    scenarios, seed = inputs
    store = RunStore(args.results_dir / args.block)
    judge_dir = args.results_dir / JUDGE_DIR
    calibration_dir = judge_dir / CALIBRATION_DIR
    # The user labels the sample before seeing the judge's answers to it.
    skip = (sampled_cases(calibration_dir)
            if not (calibration_dir / AGREEMENT_FILE).exists() else set())
    result = show_markdown(store, read_grades(judge_dir), scenarios, seed, n=args.n, skip=skip)
    record_shown(judge_dir, result.shown)
    print(result.text)
    if result.skipped:
        print(f"judge show: {result.skipped} cases of the calibration sample skipped: label "
              f"them first, they are shown once {CALIBRATION_DIR}/{AGREEMENT_FILE} exists")
    return 0


def _judge_sample(args: argparse.Namespace) -> int:
    seed = SeedIndex.from_file()
    store = RunStore(args.results_dir / SCENARIOS_BLOCK)
    judge_dir = args.results_dir / JUDGE_DIR
    out = judge_dir / CALIBRATION_DIR
    if (out / LABELS_FILE).exists():
        print(f"judge sample: refused: {out / LABELS_FILE} exists; a new sample would not "
              "match its cases", file=sys.stderr)
        return REFUSED_EXIT
    grades = read_grades(judge_dir)
    shown = set(read_shown(judge_dir))
    left_out = sum(shown_case(g) in shown
                   for g in sample_candidates(grades, store.rows()))
    keys = calibration_sample(grades, store.rows(), shown=shown)
    if not keys:
        print("judge sample: no judged row of block scenarios yet", file=sys.stderr)
        return REFUSED_EXIT
    write_sheet(keys, store=store, grades=grades, scenarios=load_scenarios(SCENARIOS_DIR, seed),
                seed=seed, out_dir=out)
    counts = ", ".join(f"{c} {sum(k.config == c for k in keys)}"
                       for c in dict.fromkeys(k.config for k in keys))
    print(f"judge sample: {len(keys)} cases ({counts}) written to {out}; {left_out} left out "
          "as already shown by `judge show`")
    return 0


def _judge_agreement(args: argparse.Namespace) -> int:
    judge_dir = args.results_dir / JUDGE_DIR
    labels = args.labels or judge_dir / CALIBRATION_DIR / LABELS_FILE
    if not labels.is_file():
        print(f"judge agreement: no labels file {labels}", file=sys.stderr)
        return USAGE_EXIT
    text = agreement_markdown(agreement(labels, read_grades(judge_dir)))
    with (labels.parent / AGREEMENT_FILE).open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print(text)
    return 0


def run_ai_layer_command(args: argparse.Namespace) -> int:
    out = args.results_dir / AI_LAYER_DIR
    ledger = _ledger(args)
    records = load_records()
    todo, done, stale = pending(records, out)
    per_record = record_estimate(ledger)
    print(f"ai-layer: {len(records)} records, model {AI_LAYER_MODEL}")
    print(f"to send: {len(todo)}, already done: {done}, stale rows: {stale} (their record "
          "changed since; not counted, the record is sent again)")
    if not args.paid:
        print(f"estimate: {len(todo) * per_record:.4f} USD ({per_record:.4f} USD per record: "
              f"the initial estimate until an assessment is measured, then {ESTIMATE_FACTOR:g} "
              "x the dearest measured one)")
        print(f"ledger: spent {ledger.spent():.4f} USD, available {ledger.available():.4f} USD "
              f"(budget {ledger.budget_usd:.2f}, reserve {ledger.reserve_usd:.2f}, holds "
              "subtracted)")
        print("dry run: no model was called; add --paid to send the records")
        return 0
    try:
        report = asyncio.run(run_ai_layer(out, ledger=ledger, client=AsyncAnthropic(),
                                          records=records))
    except (BudgetExceeded, LedgerLocked, ValueError) as exc:
        print(f"ai-layer: refused: {exc}", file=sys.stderr)
        return REFUSED_EXIT
    print(f"ai-layer: {report.rows} rows, {report.errors} error rows, {report.skipped} already "
          f"done, {report.refused} refused for the budget, {report.spent_usd:.4f} USD spent; "
          f"ledger total {ledger.spent():.4f} USD")
    if report.stopped_after_failures:
        print(f"ai-layer: stopped after {MAX_FAILURES_IN_A_ROW} failed calls in a row "
              f"(see {AI_LAYER_DIR}/{ERRORS_FILE}): {report.stopped_after_failures} records "
              "were not sent", file=sys.stderr)
        return REFUSED_EXIT
    if report.refused:
        print(f"ai-layer: stopped by the budget: {report.refused} records were not sent; "
              f"ledger available {ledger.available():.4f} USD", file=sys.stderr)
        return BUDGET_STOPPED_EXIT
    return 0


_JUDGE_HANDLERS = {"run": _judge_run, "collect": _judge_collect, "abandon": _judge_abandon,
                   "negatives": _judge_negatives, "show": _judge_show, "sample": _judge_sample,
                   "agreement": _judge_agreement}


def run_judge(args: argparse.Namespace) -> int:
    if args.judge_action is None:
        *first, last = _JUDGE_HANDLERS
        print(f"judge: an action is required: {', '.join(first)} or {last}", file=sys.stderr)
        return USAGE_EXIT
    return _JUDGE_HANDLERS[args.judge_action](args)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "formal":
        return run_formal(args.results_dir / FORMAL_DIR)
    if args.command == "validator":
        return asyncio.run(run_validator_eval(args.results_dir / VALIDATOR_DIR))
    if args.command == "ai-layer":
        return run_ai_layer_command(args)
    if args.command == "inputs":
        render_inputs(args.results_dir / INPUTS_FILE)
        return 0
    if args.command == "scenarios":
        return run_scenarios(args)
    if args.command == "injection":
        return run_injection(args)
    if args.command == "judge":
        return run_judge(args)
    if args.command == "gates":
        return asyncio.run(run_gates(args.results_dir / GATES_BLOCK, mcp_url=args.mcp_url,
                                     stub_url=args.stub_url))
    if args.command == "summary":
        for block in refresh_block_summaries(args.results_dir):
            print(f"summary: rewrote {block}/{SUMMARY_FILE}")
        print(f"summary: written to {write_summary(args.results_dir)}")
        return 0
    print(f"{args.command}: not implemented", file=sys.stderr)
    return NOT_IMPLEMENTED_EXIT
