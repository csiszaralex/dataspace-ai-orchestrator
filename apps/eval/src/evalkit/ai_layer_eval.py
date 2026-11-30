"""Block B4: the precision and recall of the validator's AI layer over a sweep of thresholds.

The 40 hand-labelled records of `RECORDS_FILE` are all SHACL-valid for their profile; half of
them are implausible members of it. Each is validated in-process by
`Aggregator(OntologyLoader(), ai=AiLayer(...))`, so the AI layer gets exactly the arguments it
gets in the service; the running service is never used (its AI layer is off). The model client
is wrapped in `MeteredClient`, which charges every call to the cost ledger as its answer
arrives. `sweep` is offline: it replays the stored assessments against every threshold of
`THRESHOLDS` with the rule of `Aggregator.validate`.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from orchestrator.models import LlmCall
from pydantic import BaseModel
from validator import aggregator as validator_aggregator
from validator.aggregator import Aggregator
from validator.layers.ai_assessment import DEFAULT_MODEL, AiLayer
from validator.models import OverallStatus
from validator.ontology_loader import OntologyLoader

from evalkit import APP_DIR
from evalkit.configs import INITIAL_AI_LAYER_ESTIMATE_USD
from evalkit.jsonl import append_model, read_models
from evalkit.ledger import CostLedger, LedgerEntry
from evalkit.report import SUMMARY_FILE, fmt_num, fmt_rate, fmt_usd, md_table
from evalkit.scenario_eval import ESTIMATE_FACTOR, next_attempt_label

RECORDS_FILE = APP_DIR / "data" / "ai_layer_records.json"
AI_LAYER_DIR = "ai_layer"        # under the results root
AI_LAYER_BLOCK = "ai_layer"      # the ledger block; also the stage of its entries
ROWS_FILE = "rows.jsonl"
ERRORS_FILE = "errors.jsonl"
# The model measured: the AI layer's own default, passed explicitly so the environment's
# VALIDATOR_AI_MODEL (read by `AiLayer.__init__`) cannot change it.
AI_LAYER_MODEL = DEFAULT_MODEL
THRESHOLDS: tuple[float, ...] = (0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9)
# A run stops after this many failed calls one after the other (a missing key or a network
# outage fails every call, and each failure is booked at the ledger's failed-call estimate).
MAX_FAILURES_IN_A_ROW = 2

Label = Literal["plausible", "implausible"]


class AiRecord(BaseModel):
    """One hand-labelled record. The label is the author's, never the AI layer's output."""

    id: str
    profile: str
    label: Label
    note: str
    record: dict[str, Any]


class AiRow(BaseModel):
    """One measured assessment. `record_sha256` is `record_sha256` of the record it was made
    for: a row whose hash no longer matches the record of that id is stale."""

    id: str
    profile: str
    label: Label
    is_semantic_match: bool
    confidence: float
    rationale: str
    record_sha256: str


class AiErrorRow(BaseModel):
    """A failed assessment: `ai_error` set, the call raised, or another model served it. It is
    never a "not warned"."""

    id: str
    profile: str
    label: Label
    detail: str
    model: str | None = None   # the served model, when the API reported one


class ThresholdRow(BaseModel):
    threshold: float
    warned: int
    true_positive: int
    precision: float | None
    recall: float | None
    shipped: bool


@dataclass
class AiLayerReport:
    rows: int = 0
    errors: int = 0
    skipped: int = 0     # records that already had a row
    refused: int = 0     # records not sent: the rest of the budget did not cover them
    # Records not sent because MAX_FAILURES_IN_A_ROW calls failed one after the other.
    stopped_after_failures: int = 0
    spent_usd: float = 0.0


def load_records(path: Path = RECORDS_FILE) -> list[AiRecord]:
    return [AiRecord.model_validate(item)
            for item in json.loads(path.read_text(encoding="utf-8"))]


def record_sha256(record: AiRecord) -> str:
    """The sha256 of the canonical JSON (sorted keys, no spaces) of the record's profile, label
    and record body: what a row was measured for. The note and the id are left out."""
    canonical = json.dumps({"profile": record.profile, "label": record.label,
                            "record": record.record},
                           sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def current_rows(rows: Sequence[AiRow], records: Sequence[AiRecord]) -> list[AiRow]:
    """The rows measured for a record as it is now: its id and its `record_sha256` match. The
    other rows are stale (the record was changed or removed) and count nowhere."""
    hashes = {r.id: record_sha256(r) for r in records}
    return [row for row in rows if hashes.get(row.id) == row.record_sha256]


def warned(row: AiRow, threshold: float) -> bool:
    """The warning rule of `Aggregator.validate` on a VALID record, with `threshold` in place of
    `WARNING_CONFIDENCE`."""
    return not row.is_semantic_match and row.confidence >= threshold


def _ratio(k: int, n: int) -> float | None:
    return k / n if n else None


def sweep(rows: Sequence[AiRow]) -> list[ThresholdRow]:
    """Per threshold, the precision and recall of the warning with `implausible` as the positive
    class. The shipped threshold is `validator.aggregator.WARNING_CONFIDENCE`, read at call
    time; ValueError when it is not one of `THRESHOLDS`."""
    shipped = validator_aggregator.WARNING_CONFIDENCE
    if shipped not in THRESHOLDS:
        raise ValueError(f"the shipped threshold {shipped} (validator.aggregator."
                         f"WARNING_CONFIDENCE) is not one of THRESHOLDS {THRESHOLDS}")
    positives = sum(r.label == "implausible" for r in rows)
    result = []
    for threshold in THRESHOLDS:
        hits = [r for r in rows if warned(r, threshold)]
        tp = sum(r.label == "implausible" for r in hits)
        result.append(ThresholdRow(threshold=threshold, warned=len(hits), true_positive=tp,
                                   precision=_ratio(tp, len(hits)),
                                   recall=_ratio(tp, positives),
                                   shipped=threshold == shipped))
    return result


def record_estimate(ledger: CostLedger) -> float:
    """The budget of one assessment: ESTIMATE_FACTOR (`evalkit.scenario_eval`) times the dearest
    measured call of the ledger's `ai_layer` block (each label is one attempt,
    `next_attempt_label`; estimated entries never count), or INITIAL_AI_LAYER_ESTIMATE_USD
    until one is measured, the rule of `evalkit.judge.request_estimate`."""
    observed = ledger.max_observed(AI_LAYER_BLOCK, "", measured_only=True)
    return INITIAL_AI_LAYER_ESTIMATE_USD if observed is None else ESTIMATE_FACTOR * observed


def pending(records: Sequence[AiRecord], out_dir: Path) -> tuple[list[AiRecord], int, int]:
    """(the records to send, the number already done, the number of stale rows): a record with
    a current row (`current_rows`) is done; one with only error rows, stale rows or none is
    sent."""
    rows = read_models(out_dir / ROWS_FILE, AiRow)
    done = {row.id for row in current_rows(rows, records)}
    return ([r for r in records if r.id not in done], sum(r.id in done for r in records),
            len(rows) - len(current_rows(rows, records)))


class _Messages:
    def __init__(self, inner: Any, on_usage: Callable[[str, Any], None],
                 on_failure: Callable[[BaseException], None] | None) -> None:
        self._inner = inner
        self._on_usage = on_usage
        self._on_failure = on_failure

    async def parse(self, **kwargs: Any) -> Any:
        try:
            response = await self._inner.beta.messages.parse(**kwargs)
        except BaseException as exc:
            # Also KeyboardInterrupt and cancellation, which `AiLayer.assess` does not catch:
            # booked before they propagate, as `judge_transport.judge_sync` does.
            if self._on_failure is not None:
                self._on_failure(exc)
            raise
        self._on_usage(str(getattr(response, "model", None) or ""),
                       getattr(response, "usage", None))
        return response


class _Beta:
    def __init__(self, messages: _Messages) -> None:
        self.messages = messages


class MeteredClient:
    """The call path `AiLayer.assess` uses (`client.beta.messages.parse`), passed through to
    `inner`; `on_usage(served model, usage)` is called once per call that returned, before the
    response goes back to the caller. A call that raised (any BaseException) calls
    `on_failure(exception)` instead, then the exception propagates."""

    def __init__(self, inner: Any, on_usage: Callable[[str, Any], None],
                 on_failure: Callable[[BaseException], None] | None = None) -> None:
        self.beta = _Beta(_Messages(inner, on_usage, on_failure))


def _tokens(usage: Any, name: str) -> int:
    return int(getattr(usage, name, 0) or 0)


async def _preflight(aggregator: Aggregator, records: Sequence[AiRecord]) -> None:
    """Every record must be VALID without the AI layer, or the warning rule does not apply."""
    bad = []
    for record in records:
        result = await aggregator.validate(record.record, record.profile, record.id)
        if result.overall_status != OverallStatus.VALID or result.shacl_violations:
            bad.append(f"{record.id} ({result.overall_status.value})")
    if bad:
        raise ValueError(f"records not SHACL-valid without the AI layer: {', '.join(bad)}")


async def run_ai_layer(out_dir: Path, *, ledger: CostLedger, client: Any,
                       records: Sequence[AiRecord] | None = None) -> AiLayerReport:
    """Assess every record without a row once, inside `ledger.paid_session()`, and rewrite
    summary.md.

    In order: every record is checked VALID without the AI layer (ValueError otherwise, before
    any call); `ledger.require` for the estimate of all records to send; then one call per
    record, one after the other. Before each call the rest of the budget must cover
    `record_estimate`, or that record and every later one is refused. Per record the ledger
    entry is written first (as the answer arrives, by `MeteredClient`), then its row or error
    row. A call that raised carries no usage: it is booked as a failed call, which the ledger
    charges an estimate (`CostLedger.record_calls`, the "exception:" stop reason), before the
    exception goes on; a KeyboardInterrupt or a cancellation then ends the run. After
    MAX_FAILURES_IN_A_ROW error rows one after the other (a raised call, `ai_error`, another
    served model) the remaining records are not sent (`stopped_after_failures`)."""
    records = list(load_records() if records is None else records)
    loader = OntologyLoader()
    await _preflight(Aggregator(loader, ai=None), records)
    report = AiLayerReport()
    with ledger.paid_session():
        todo, report.skipped, _ = pending(records, out_dir)   # read under the lock
        if todo:
            needed = record_estimate(ledger) * len(todo)
            ledger.require(needed, f"{AI_LAYER_BLOCK}: {len(todo)} records, estimate "
                                   f"{needed:.4f} USD")
        spent_before = ledger.spent()
        label = ""
        served: list[str] = []

        def charge(model: str, usage: Any) -> None:
            served.append(model)
            ledger.record_usage(
                AI_LAYER_BLOCK, label, model=model or AI_LAYER_MODEL, stage=AI_LAYER_BLOCK,
                input_tokens=_tokens(usage, "input_tokens"),
                output_tokens=_tokens(usage, "output_tokens"),
                cache_read=_tokens(usage, "cache_read_input_tokens"),
                cache_write=_tokens(usage, "cache_creation_input_tokens"))

        def charge_failed(exc: BaseException) -> None:
            ledger.record_calls(AI_LAYER_BLOCK, label, [LlmCall(
                stage=AI_LAYER_BLOCK, requested_model=AI_LAYER_MODEL, model=AI_LAYER_MODEL,
                input_tokens=0, output_tokens=0, duration_ms=0, fallback_used=False,
                stop_reason=f"exception:{type(exc).__name__}")])

        metered = MeteredClient(client, charge, charge_failed)
        aggregator = Aggregator(loader, ai=AiLayer(client=metered, model=AI_LAYER_MODEL))
        failures_in_a_row = 0
        for index, record in enumerate(todo):
            if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                report.stopped_after_failures = len(todo) - index
                break
            if ledger.available() < record_estimate(ledger):
                report.refused = len(todo) - index
                break
            label = next_attempt_label(record.id, ledger.labels(AI_LAYER_BLOCK))
            served.clear()
            result = await aggregator.validate(record.record, record.profile, record.id)
            model = served[0] if served else None
            detail = result.ai_error
            if served and not (model or "").startswith(AI_LAYER_MODEL):
                detail = f"served by {model or '(not reported)'}, requested {AI_LAYER_MODEL}"
            assessment = result.ai_assessment
            if detail is not None or assessment is None:
                append_model(out_dir / ERRORS_FILE, AiErrorRow(
                    id=record.id, profile=record.profile, label=record.label,
                    detail=detail or "no assessment and no ai_error", model=model))
                report.errors += 1
                failures_in_a_row += 1
                continue
            failures_in_a_row = 0
            append_model(out_dir / ROWS_FILE, AiRow(
                id=record.id, profile=record.profile, label=record.label,
                is_semantic_match=assessment.is_semantic_match,
                confidence=assessment.confidence, rationale=assessment.rationale,
                record_sha256=record_sha256(record)))
            report.rows += 1
        report.spent_usd = ledger.spent() - spent_before
    write_summary(out_dir, ledger, records)
    return report


# --- the report ----------------------------------------------------------------------------

def _yes(flag: bool) -> str:
    return "igen" if flag else ""


def summary_markdown(stored: Sequence[AiRow], errors: Sequence[AiErrorRow],
                     records: Sequence[AiRecord], ledger: CostLedger) -> str:
    """`stored`: every row of rows.jsonl; only the current ones (`current_rows`) count."""
    rows = current_rows(stored, records)
    sweep_rows = sweep(rows)
    positives = sum(r.label == "implausible" for r in rows)
    measured = {r.id for r in rows}
    error_only = {e.id for e in errors} - measured
    lines = ["# B4 blokk: az AI-réteg figyelmeztetési küszöbe", "",
             f"{len(records)} kézzel címkézett, SHACL szerint érvényes rekord a négy "
             "rekordprofilon, profilonként 5 hihető és 5 nem hihető. Az AI-réteg modellje "
             f"`{AI_LAYER_MODEL}`, a hívás folyamaton belül történik "
             "(`Aggregator(OntologyLoader(), ai=AiLayer(...))`). Figyelmeztetett egy rekord a t "
             "küszöbön, ha az értékelés szerint nem tartozik a profilhoz, és a bizonyossága "
             "legalább t. A pozitív osztály a nem hihető rekord.", "",
             f"Mért rekord: {len(rows)}, ebből nem hihető: {positives}. Csak hibasorral "
             f"rendelkező rekord: {len(error_only)}, hibasor összesen: {len(errors)}. A "
             "hibasor nem számít sem figyelmeztetettnek, sem nem figyelmeztetettnek. Mérés "
             f"nélküli rekord: {len(records) - len(measured) - len(error_only)}. Elavult sor "
             f"(a rekord azóta megváltozott, ezért nem számít): {len(stored) - len(rows)}.", "",
             "## Küszöbsöprés", "",
             "A pontosság nevezője a figyelmeztetett rekordok száma, a felidézésé a mért nem "
             "hihető rekordoké. A szállított küszöb a validátor `WARNING_CONFIDENCE` értéke.", ""]
    lines.append(md_table(
        ["Küszöb", "Figyelmeztetett", "Valódi pozitív", "Pontosság", "Felidézés", "Szállított"],
        [[fmt_num(r.threshold, 2), r.warned, r.true_positive,
          fmt_rate(r.true_positive, r.warned), fmt_rate(r.true_positive, positives),
          _yes(r.shipped)] for r in sweep_rows]))
    shipped = validator_aggregator.WARNING_CONFIDENCE
    lines += ["", f"## Figyelmeztetett rekordok profilonként a szállított küszöbön "
              f"({fmt_num(shipped, 2)})", ""]
    profiles = list(dict.fromkeys(r.profile for r in records))
    hits = Counter(r.profile for r in rows if warned(r, shipped))
    real = Counter(r.profile for r in rows if warned(r, shipped) and r.label == "implausible")
    lines.append(md_table(
        ["Profil", "Mért", "Figyelmeztetett", "Ebből nem hihető"],
        [[p, sum(r.profile == p for r in rows), hits[p], real[p]] for p in profiles]))
    entries = [e for e in read_models(ledger.path, LedgerEntry) if e.block == AI_LAYER_BLOCK]
    estimated = sum(e.cost_usd for e in entries if e.estimated)
    lines += ["", "## Költség", "",
              f"A főkönyv `{AI_LAYER_BLOCK}` blokkja: {len(entries)} hívás, "
              f"{fmt_usd(sum(e.cost_usd for e in entries))}, ebből becsült (hibás hívás) "
              f"{fmt_usd(estimated)}.", ""]
    if errors:
        lines += ["## Hibasorok", "",
                  md_table(["Rekord", "Profil", "Kiszolgáló modell", "Hiba"],
                           [[e.id, e.profile, e.model or "", e.detail] for e in errors]), ""]
    return "\n".join(lines)


def write_summary(out_dir: Path, ledger: CostLedger,
                  records: Sequence[AiRecord] | None = None) -> None:
    records = list(load_records() if records is None else records)
    text = summary_markdown(read_models(out_dir / ROWS_FILE, AiRow),
                            read_models(out_dir / ERRORS_FILE, AiErrorRow), records, ledger)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / SUMMARY_FILE).write_text(text, encoding="utf-8", newline="\n")
