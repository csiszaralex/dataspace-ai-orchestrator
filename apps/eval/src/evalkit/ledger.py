"""The cost ledger: every paid model call is written here, and paid work asks it first.

The ledger file is append-only JSON lines (one `LedgerEntry` per line). Every
`CostLedger` reads the file, never only its own appends, so the budget holds across
restarts and across instances.
"""

import json
import os
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from orchestrator.models import LlmCall
from pydantic import BaseModel

from evalkit.jsonl import append_model, read_models
from evalkit.prices import Prices, call_cost_usd

# The one ledger of every paid block, under the results root.
LEDGER_FILE = "ledger.jsonl"
# The open holds of a ledger (`CostLedger.place_hold`) live next to it, in
# `<ledger file><HOLDS_SUFFIX>`: a JSON object of label -> USD.
HOLDS_SUFFIX = ".holds.json"

DEFAULT_BUDGET_USD = 50.0
DEFAULT_RESERVE_USD = 4.0

# The orchestrator's default max_tokens (`LlmClient.__init__`, env MAX_TOKENS="16000"):
# the most a failed call can have produced before it failed.
WORST_CASE_OUTPUT_TOKENS = 16000

# Prefix of `LlmCall.stop_reason` for a call that raised (`LlmClient._record_exception`).
_EXCEPTION_PREFIX = "exception:"


class BudgetExceeded(RuntimeError):  # noqa: N818 (public name, used by the CLI and the tests)
    pass


class LedgerLocked(RuntimeError):  # noqa: N818 (named like BudgetExceeded)
    pass


class LedgerEntry(BaseModel):
    at: str
    block: str
    label: str
    model: str
    stage: str
    input_tokens: int
    output_tokens: int
    cache_read: int
    cache_write: int
    batch: bool
    estimated: bool
    cost_usd: float


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class CostLedger:
    """The ledger of one ledger file.

    Only one paid process may run at a time on a ledger file. Paid work runs inside
    `paid_session()`, which holds an exclusive lock file (`<ledger file>.lock`) and
    re-reads the ledger on entry; `record_calls`, `record_usage`, `require`, `place_hold` and
    `release_hold` raise RuntimeError outside a session. `spent`, `available`, `holds` and
    `max_observed` need no session (dry runs use them) and re-read the files on every call.

    A hold is money committed but not yet charged (a submitted batch whose usage is known
    only when it is collected): `available` subtracts the open holds, `spent` does not count
    them, and no ledger entry is written for them.
    """

    def __init__(
        self,
        path: Path,
        prices: Prices,
        *,
        budget_usd: float = DEFAULT_BUDGET_USD,
        reserve_usd: float = DEFAULT_RESERVE_USD,
    ) -> None:
        self.path = path
        self.lock_path = path.with_name(path.name + ".lock")
        self.holds_path = path.with_name(path.name + HOLDS_SUFFIX)
        self.prices = prices
        self.budget_usd = budget_usd
        self.reserve_usd = reserve_usd
        self._in_session = False
        self._entries = read_models(path, LedgerEntry)

    @contextmanager
    def paid_session(self) -> Iterator[None]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise LedgerLocked(self._locked_message()) from None
        owner = f"pid {os.getpid()} at {_now()} {uuid.uuid4().hex}\n"
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(owner)
            self._entries = read_models(self.path, LedgerEntry)
            self._in_session = True
            yield
        finally:
            self._in_session = False
            # Remove only our own lock: if someone deleted it by hand and another process
            # took a new one, that lock must survive this session's exit.
            if self._lock_content() == owner:
                self.lock_path.unlink(missing_ok=True)

    def record_calls(
        self, block: str, label: str, calls: Sequence[LlmCall], *, batch: bool = False
    ) -> float:
        """Write one entry per call and return their total cost. A call is priced by the
        model that served it (`LlmCall.model`). A failed call (`stop_reason` starting
        with "exception:") carries no usage, so it is charged an estimate."""
        self._require_session("record_calls")
        total = 0.0
        for call in calls:
            if call.stop_reason.startswith(_EXCEPTION_PREFIX):
                total += self._append(
                    block, label, model=call.model, stage=call.stage,
                    input_tokens=call.input_tokens, output_tokens=call.output_tokens,
                    cache_read=call.cache_read_input_tokens,
                    cache_write=call.cache_creation_input_tokens, batch=batch,
                    estimated=True, cost=self._failed_call_estimate(call, batch=batch),
                )
            else:
                total += self.record_usage(
                    block, label, model=call.model, stage=call.stage,
                    input_tokens=call.input_tokens, output_tokens=call.output_tokens,
                    cache_read=call.cache_read_input_tokens,
                    cache_write=call.cache_creation_input_tokens, batch=batch,
                )
        return total

    def record_usage(
        self,
        block: str,
        label: str,
        *,
        model: str,
        stage: str,
        input_tokens: int,
        output_tokens: int,
        cache_read: int = 0,
        cache_write: int = 0,
        batch: bool = False,
    ) -> float:
        """Write one entry and return its cost. A model without a price never raises here
        (the money is already spent): it is charged the dearest rates of prices.json, and
        the entry keeps its model id and is marked estimated."""
        self._require_session("record_usage")
        cost, estimated = self._price(
            model, input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read=cache_read, cache_write=cache_write, batch=batch,
        )
        return self._append(
            block, label, model=model, stage=stage, input_tokens=input_tokens,
            output_tokens=output_tokens, cache_read=cache_read, cache_write=cache_write,
            batch=batch, estimated=estimated, cost=cost,
        )

    def spent(self) -> float:
        return sum(entry.cost_usd for entry in self._current())

    def available(self) -> float:
        return self.budget_usd - self.reserve_usd - self.spent() - sum(self.holds().values())

    def holds(self) -> dict[str, float]:
        """The open holds, label -> USD; {} when there is none."""
        if not self.holds_path.exists():
            return {}
        data = json.loads(self.holds_path.read_text(encoding="utf-8"))
        return {str(label): float(usd) for label, usd in data.items()}

    def place_hold(self, label: str, usd: float) -> None:
        """Keep `usd` out of `available` under `label` until `release_hold(label)`."""
        self._require_session("place_hold")
        if usd < 0:
            raise ValueError(f"a hold must not be negative, got {usd}")
        holds = self.holds()
        holds[label] = usd
        self._write_holds(holds)

    def release_hold(self, label: str) -> None:
        """Remove the hold `label`; an unknown label is a no-op."""
        self._require_session("release_hold")
        holds = self.holds()
        if holds.pop(label, None) is not None:
            self._write_holds(holds)

    def max_observed(self, block: str, label_prefix: str, *, measured_only: bool = False,
                     batch: bool | None = None) -> float | None:
        """The dearest label of `block` whose label starts with `label_prefix`, as the
        total of that label's entries (a label is one run, its entries are the run's
        calls); None when there is no such label. `measured_only` leaves out the estimated
        entries (a failed call booked at a worst case is no measured price); `batch` keeps
        only the entries of that batch flag."""
        totals: dict[str, float] = {}
        for entry in self._current():
            if (entry.block == block and entry.label.startswith(label_prefix)
                    and not (measured_only and entry.estimated)
                    and (batch is None or entry.batch == batch)):
                totals[entry.label] = totals.get(entry.label, 0.0) + entry.cost_usd
        return max(totals.values()) if totals else None

    def max_observed_in_mode(self, block: str, label_prefix: str, *,
                             batch: bool) -> float | None:
        """`max_observed` of the measured entries with the batch flag `batch`; when only the
        other flag has been measured, its dearest label rescaled to this flag
        (`_rescale_to_mode`); None when nothing is measured."""
        same = self.max_observed(block, label_prefix, measured_only=True, batch=batch)
        if same is not None:
            return same
        other = self.max_observed(block, label_prefix, measured_only=True, batch=not batch)
        return self._rescale_to_mode(other, batch=batch) if other is not None else None

    def _rescale_to_mode(self, cost: float, *, batch: bool) -> float:
        """A cost measured with the other batch flag, as it would be with `batch`: times the
        batch multiplier of prices.json into a batch, divided by it out of one."""
        multiplier = self.prices.batch_multiplier
        return cost * multiplier if batch else cost / multiplier

    def labels(self, block: str) -> set[str]:
        """Every label `block` has an entry for."""
        return {entry.label for entry in self._current() if entry.block == block}

    def require(self, estimate_usd: float, what: str) -> None:
        self._require_session("require")
        available = self.available()
        if estimate_usd > available:
            raise BudgetExceeded(
                f"{what}: estimate {estimate_usd:.4f} USD exceeds the available "
                f"{available:.4f} USD (budget {self.budget_usd:.2f}, reserve "
                f"{self.reserve_usd:.2f}, spent {self.spent():.4f})"
            )

    def _current(self) -> list[LedgerEntry]:
        """The entries of the file. Inside a session this instance is the only writer, so
        its entries are current; outside one, another process may have appended."""
        if not self._in_session:
            self._entries = read_models(self.path, LedgerEntry)
        return self._entries

    def _require_session(self, method: str) -> None:
        if not self._in_session:
            raise RuntimeError(
                f"CostLedger.{method} must run inside CostLedger.paid_session(), which "
                "holds the ledger lock"
            )

    def _write_holds(self, holds: dict[str, float]) -> None:
        """Replace the holds file in one step (a temporary file, then `os.replace`)."""
        if not holds:
            self.holds_path.unlink(missing_ok=True)
            return
        temporary = self.holds_path.with_name(self.holds_path.name + ".tmp")
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(holds, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.holds_path)

    def _lock_content(self) -> str | None:
        """The text of the lock file; None when it is missing or unreadable."""
        try:
            return self.lock_path.read_text(encoding="utf-8")
        except OSError:
            return None

    def _locked_message(self) -> str:
        content = self._lock_content()
        holder = "(unreadable)" if content is None else content.strip() or "(empty)"
        return (
            f"the ledger is locked by {self.lock_path} ({holder}). Only one paid process "
            "may run at a time on a ledger. A lock left by a crashed process must be "
            "removed by hand, after checking that no paid command is running."
        )

    def _priced_id(self, model: str) -> str | None:
        try:
            return self.prices.resolve(model)
        except KeyError:
            return None

    def _failed_call_estimate(self, call: LlmCall, *, batch: bool) -> float:
        """The dearest measured entry of the same stage and model (dated snapshots resolve
        to their model) with the same batch flag; when only entries with the other flag
        exist, the dearest of those scaled by the batch multiplier. Without any,
        `WORST_CASE_OUTPUT_TOKENS` output tokens of that model (of the dearest rates for
        a model without a price). Earlier estimates are not a basis, or one worst case
        would set the price of every later failure."""
        model_id = self._priced_id(call.model) or call.model
        measured = [
            entry
            for entry in self._entries
            if not entry.estimated
            and entry.stage == call.stage
            and (self._priced_id(entry.model) or entry.model) == model_id
        ]
        same_flag = [entry.cost_usd for entry in measured if entry.batch == batch]
        if same_flag:
            return max(same_flag)
        if measured:
            return self._rescale_to_mode(max(entry.cost_usd for entry in measured), batch=batch)
        cost, _ = self._price(
            call.model, input_tokens=0, output_tokens=WORST_CASE_OUTPUT_TOKENS,
            cache_read=0, cache_write=0, batch=batch,
        )
        return cost

    def _price(
        self,
        model: str,
        *,
        input_tokens: int,
        output_tokens: int,
        cache_read: int,
        cache_write: int,
        batch: bool,
    ) -> tuple[float, bool]:
        """(cost, estimated): the price of `model`, or the dearest rates of prices.json
        (estimated) when `model` has no price (`prices.call_cost_usd`)."""
        return call_cost_usd(
            self.prices, model, input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read=cache_read, cache_write=cache_write, batch=batch,
        )

    def _append(
        self,
        block: str,
        label: str,
        *,
        model: str,
        stage: str,
        input_tokens: int,
        output_tokens: int,
        cache_read: int,
        cache_write: int,
        batch: bool,
        estimated: bool,
        cost: float,
    ) -> float:
        entry = LedgerEntry(
            at=_now(), block=block, label=label, model=model, stage=stage,
            input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read=cache_read, cache_write=cache_write,
            batch=batch, estimated=estimated, cost_usd=cost,
        )
        append_model(self.path, entry)
        self._entries.append(entry)
        return cost
