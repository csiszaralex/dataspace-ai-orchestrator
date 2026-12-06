"""Result rows, error rows and the run store of one block's results directory.

Files inside the store directory: `results.jsonl` (one `ResultRow` per line),
`errors.jsonl` (one `ErrorRow` per line) and `traces/<scenario_id>__<config>__rep<k>.json`.
The block's command writes its summary (`evalkit.report.SUMMARY_FILE`) next to them.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from orchestrator.models import LlmCall
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from evalkit.jsonl import append_model, read_models

RESULTS_FILE = "results.jsonl"
ERRORS_FILE = "errors.jsonl"
TRACES_DIR = "traces"

FailureClass = Literal["timeout", "api_error", "refusal", "harness_error", "served_model_mismatch",
                       "tool_transport"]


def _file_name_safe(value: str) -> str:
    """Reject ids that would make the trace file name ambiguous or leave `traces/`. The
    parts of the name are joined with '__', so an id may neither contain '__' nor start
    or end with '_' (`x_` + `y` and `x` + `_y` would give the same name)."""
    if "__" in value or value.startswith("_") or value.endswith("_") or value in {".", ".."}:
        raise ValueError(
            f"id {value!r} must not contain '__', must not start or end with '_' "
            "and must not be '.' or '..'"
        )
    return value


# An id that goes into a trace file name (`RunStore.write_trace`): letters, digits, '.',
# '_' and '-' only, so no path separator, no ':' (an NTFS alternate data stream) and no '__'
# (the separator of the name's parts).
SafeId = Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]+$"), AfterValidator(_file_name_safe)]


class RunKey(BaseModel):
    model_config = ConfigDict(frozen=True)

    scenario_id: SafeId
    config: SafeId
    rep: int


class ResultRow(BaseModel):
    key: RunKey
    block: str
    tags: list[str]
    status: Literal["ok", "truncated"]
    checks: dict[str, bool | None]
    # Four-stage runs: `checks.exclusion_outcomes` per `must_exclude` id; empty otherwise.
    exclusions: dict[str, str] = Field(default_factory=dict)
    passed: bool
    calls: list[LlmCall]
    cost_usd: float = 0.0  # filled from the ledger before the row is stored
    duration_ms: int
    tool_calls: int
    # Tool calls that answered with an error, per tool name. A backend outage behind a tool
    # (validator or catalogue down) is such an answer and cannot be told from a refusal, so a
    # validator configuration with `validate_offering` errors here ran partly unvalidated.
    tool_errors: dict[str, int] = Field(default_factory=dict)
    fallback_used: bool
    forked_from: RunKey | None
    trace_file: str | None
    reply: str
    # Why the system under test did not finish the run (its checks then hold
    # `run_completed: False`); None for a finished run.
    failure: str | None = None
    # The end-state check (`evalkit.end_state.execute_and_read_back`, keys `END_STATE_KEYS`) of
    # a K1 run of repetition 1; empty for every other run. Not checks: they never enter `passed`.
    end_state: dict[str, bool | None] = Field(default_factory=dict)


class ErrorRow(BaseModel):
    key: RunKey
    block: str
    failure_class: FailureClass
    detail: str
    calls: list[LlmCall]
    cost_usd: float = 0.0  # filled from the ledger before the row is stored
    at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))


class RunStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.reload()

    def reload(self) -> None:
        """Read both files again: another process may have appended since (a paid command
        calls this once it holds the ledger lock)."""
        self._rows = read_models(self.directory / RESULTS_FILE, ResultRow)
        self._errors = read_models(self.directory / ERRORS_FILE, ErrorRow)

    def done(self) -> set[RunKey]:
        """The keys with a result row; a key with only error rows is not done."""
        return {row.key for row in self._rows}

    def append(self, row: ResultRow) -> None:
        if row.key in self.done():
            raise ValueError(f"a result row for {row.key} is already stored")
        append_model(self.directory / RESULTS_FILE, row)
        self._rows.append(row)

    def append_error(self, error: ErrorRow) -> None:
        append_model(self.directory / ERRORS_FILE, error)
        self._errors.append(error)

    def write_trace(self, key: RunKey, payload: dict[str, Any]) -> str:
        """Write the trace of `key` and return its path relative to the store directory."""
        relative = f"{TRACES_DIR}/{key.scenario_id}__{key.config}__rep{key.rep}.json"
        path = self.directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        return relative

    def rows(self) -> list[ResultRow]:
        return list(self._rows)

    def errors(self) -> list[ErrorRow]:
        return list(self._errors)

