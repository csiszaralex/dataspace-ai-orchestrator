"""The judge's model calls: synchronous (`judge_sync`) and through the Message Batches API
(`submit_batch`, then `collect_batch`). Every judged request is charged to the ledger's
`judge` block (`record_usage`, one label per attempt); a request without a usable verdict is a
`JudgeError`, never a grade.

The synchronous call is `client.beta.messages.parse` as in `orchestrator.llm.LlmClient.parse`
(adaptive thinking, the server-side refusal fallback `fallbacks="default"` with the beta
`SERVER_FALLBACK_BETA`), plus `output_config={"effort": EFFORT}`, which the SDK merges with the
format it builds from `output_format`. The batch request carries the same fields without
`fallbacks` and the beta (the Batches API rejects `fallbacks`); there the structured output is
`output_config.format`, the JSON schema the parse helper would send (`transform_schema` of the
`JudgeVerdict` schema), and the text is validated as the helper validates it.

A submitted batch holds its estimate in the ledger (`CostLedger.place_hold`) from before the
create call until `collect_batch` has charged its usage; see `submit_batch` for the
"submitting" marker and `abandon` for a create call that never returned.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final, cast

from anthropic import APIError, APIStatusError, AsyncAnthropic, transform_schema
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request
from orchestrator.llm import SERVER_FALLBACK_BETA
from orchestrator.models import LlmCall
from pydantic import BaseModel, TypeAdapter, ValidationError

from evalkit.jsonl import append_model, read_models
from evalkit.judge import (
    JUDGE_BLOCK,
    JUDGE_MODEL,
    JUDGE_STAGE,
    Grade,
    JudgeError,
    JudgeRequest,
    JudgeVerdict,
    PendingBatch,
    append_error,
    append_grade,
    grade_of,
    pending_path,
    read_errors,
    read_grades,
    read_pending,
    save_pending,
)
from evalkit.ledger import CostLedger
from evalkit.scenario_eval import next_attempt_label

MAX_TOKENS = 2000
EFFORT: Final = "medium"
COLLECTED_DIR = "batches"      # a collected batch's record moves here
CHARGES_SUFFIX = ".charges.jsonl"
HOLD_PREFIX = "judge-batch:"   # the ledger hold of a submitted batch: <prefix><block>:<uuid>
# The answers to a create call that prove no batch was created (the request was rejected as
# it stands). Any other failure may come after the batch was created.
NOT_CREATED_STATUSES: frozenset[int] = frozenset({400, 401, 403, 404, 413, 422})
_SCHEMA: dict[str, Any] = transform_schema(TypeAdapter(JudgeVerdict).json_schema())


def _common(request: JudgeRequest) -> dict[str, Any]:
    return {"model": JUDGE_MODEL, "max_tokens": MAX_TOKENS, "system": request.system,
            "messages": [{"role": "user", "content": request.user}],
            "thinking": {"type": "adaptive"}}


def sync_kwargs(request: JudgeRequest) -> dict[str, Any]:
    return {**_common(request), "output_format": JudgeVerdict,
            "output_config": {"effort": EFFORT},
            "fallbacks": "default", "betas": [SERVER_FALLBACK_BETA]}


def batch_params(request: JudgeRequest) -> MessageCreateParamsNonStreaming:
    """The `params` of one batch entry (the claude-api skill's batches.md, "Create a Batch"):
    the fields of `_common`, no `fallbacks`, no beta."""
    params = {**_common(request),
              "output_config": {"effort": EFFORT,
                                "format": {"type": "json_schema", "schema": _SCHEMA}}}
    return cast(MessageCreateParamsNonStreaming, params)


def _next_label(ledger: CostLedger, custom_id: str) -> str:
    return next_attempt_label(custom_id, ledger.labels(JUDGE_BLOCK))


def _charge(ledger: CostLedger, label: str, model: str, usage: Any, *, batch: bool) -> None:
    ledger.record_usage(
        JUDGE_BLOCK, label, model=model,
        stage=JUDGE_STAGE, input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        cache_read=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        cache_write=int(getattr(usage, "cache_creation_input_tokens", 0) or 0), batch=batch)


def _charge_failed(ledger: CostLedger, custom_id: str, exc: BaseException) -> None:
    """A call that raised carries no usage: booked as a failed call, which the ledger charges
    an estimate (`CostLedger.record_calls`, the "exception:" stop reason)."""
    call = LlmCall(stage=JUDGE_STAGE, requested_model=JUDGE_MODEL, model=JUDGE_MODEL,
                   input_tokens=0, output_tokens=0, duration_ms=0, fallback_used=False,
                   stop_reason=f"exception:{type(exc).__name__}")
    ledger.record_calls(JUDGE_BLOCK, _next_label(ledger, custom_id), [call])


def _finish(request: JudgeRequest, verdict: JudgeVerdict | None, stop: str | None, model: str,
            out_dir: Path, batch_id: str | None) -> Grade | None:
    """The grade of a verdict, written to the grades file; a JudgeError instead when the answer
    did not end normally or yielded no verdict."""
    if stop != "end_turn" or verdict is None:
        detail = (f"stop_reason {stop}" if stop != "end_turn" else "no structured output")
        append_error(out_dir, JudgeError(custom_id=request.custom_id,
                                         block=request.context.block, detail=detail,
                                         batch_id=batch_id))
        return None
    grade = grade_of(request, verdict, model)
    append_grade(out_dir, grade)
    return grade


async def judge_sync(requests: Sequence[JudgeRequest], *, client: AsyncAnthropic,
                     ledger: CostLedger, out_dir: Path, concurrency: int = 4) -> list[Grade]:
    """Judge each request with one synchronous call, inside `ledger.paid_session()`. Each
    answer is charged as it arrives, then its grade or error is written."""
    semaphore = asyncio.Semaphore(concurrency)

    async def one(request: JudgeRequest) -> Grade | None:
        async with semaphore:
            try:
                response: Any = await client.beta.messages.parse(**sync_kwargs(request))
            except (ValidationError, APIError) as exc:
                _charge_failed(ledger, request.custom_id, exc)
                append_error(out_dir, JudgeError(
                    custom_id=request.custom_id, block=request.context.block,
                    detail=f"{type(exc).__name__}: {exc}"))
                return None
            except BaseException as exc:
                _charge_failed(ledger, request.custom_id, exc)
                raise
            model = str(getattr(response, "model", None) or JUDGE_MODEL)
            _charge(ledger, _next_label(ledger, request.custom_id), model,
                    getattr(response, "usage", None), batch=False)
            return _finish(request, getattr(response, "parsed_output", None),
                           getattr(response, "stop_reason", None), model, out_dir, None)

    results = await asyncio.gather(*(one(r) for r in requests))
    return [grade for grade in results if grade is not None]




async def submit_batch(requests: Sequence[JudgeRequest], *, client: AsyncAnthropic,
                       ledger: CostLedger, out_dir: Path, estimate_usd: float) -> str:
    """Send the requests of one block as one Message Batch, inside `ledger.paid_session()`.

    Before the create call the "submitting" marker (`PendingBatch` without a batch id:
    the requests, the estimate, the time) is written and a hold for `estimate_usd` placed
    (`CostLedger.place_hold`), so the batch's money counts against the budget until
    `collect_batch` charges its usage; after the call returns, its batch id is written into
    the same record. The call is made once, without the SDK's retries
    (`client.with_options(max_retries=0)`), so an error status describes the only attempt.
    Only a status in NOT_CREATED_STATUSES proves that no batch was created: then the marker
    and the hold are removed and the error is raised. On any other failure (5xx, 408, 409,
    429, a connection error, a timeout) both stay, because the batch may exist at the
    provider (`judge abandon`), and the error is raised. Raises ValueError for requests of
    several blocks or none, FileExistsError while the block has a record."""
    blocks = {r.context.block for r in requests}
    if len(blocks) != 1:
        raise ValueError(f"a batch holds the requests of one block, got {sorted(blocks)}")
    [block] = blocks
    pending = PendingBatch(block=block, requests=list(requests), estimate_usd=estimate_usd,
                           hold_label=f"{HOLD_PREFIX}{block}:{uuid.uuid4().hex}")
    save_pending(out_dir, pending, new=True)
    ledger.place_hold(pending.hold_label, estimate_usd)
    try:
        once: Any = client.with_options(max_retries=0)
        batch: Any = await once.messages.batches.create(requests=[
            Request(custom_id=r.custom_id, params=batch_params(r)) for r in requests])
    except APIStatusError as exc:
        if exc.status_code not in NOT_CREATED_STATUSES:
            raise
        ledger.release_hold(pending.hold_label)
        pending_path(out_dir, block).unlink()
        raise
    save_pending(out_dir, pending.model_copy(update={"batch_id": str(batch.id)}))
    return str(batch.id)


def abandon(out_dir: Path, block: str, ledger: CostLedger) -> PendingBatch:
    """Remove the "submitting" marker of `block` and release its hold, inside
    `ledger.paid_session()`: for a marker whose create call never returned, after the user
    found no such batch at the provider. Refuses (ValueError) a record that has a batch id:
    that batch exists and is collected instead; FileNotFoundError without a record."""
    path = pending_path(out_dir, block)
    if not path.exists():
        raise FileNotFoundError(f"block {block} has no pending record ({path})")
    pending = PendingBatch.model_validate_json(path.read_text(encoding="utf-8"))
    if pending.batch_id is not None:
        raise ValueError(f"block {block} has batch {pending.batch_id}: collect it instead")
    ledger.release_hold(pending.hold_label)
    path.unlink()
    return pending


class BatchCharge(BaseModel):
    """One line of a batch's charges file: the ledger label chosen for an entry (written
    before the charge), then the same line with `charged` true (written after it)."""

    custom_id: str
    label: str
    charged: bool = False


def _charges_path(out_dir: Path, batch_id: str) -> Path:
    """The charges of one batch, named by its id and kept where the collected record goes
    (`batches/`), so nothing has to move it and a rerun of any collect finds it."""
    return out_dir / COLLECTED_DIR / f"{batch_id}{CHARGES_SUFFIX}"


def _archive_record(out_dir: Path, pending: PendingBatch) -> None:
    """Move the collected batch's record from `pending/` to `batches/`: the last step."""
    assert pending.batch_id is not None
    target = out_dir / COLLECTED_DIR / f"{pending.batch_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    pending_path(out_dir, pending.block).replace(target)


def _verdict_of(message: Any) -> JudgeVerdict | None:
    """The first text block validated as `JudgeVerdict`, as the SDK's parse helper does
    (`ParsedBetaMessage.parsed_output`); raises pydantic.ValidationError for invalid JSON."""
    for block in getattr(message, "content", None) or []:
        if getattr(block, "type", None) == "text":
            return JudgeVerdict.model_validate_json(block.text)
    return None


def _store_entry(pending: PendingBatch, request: JudgeRequest, result: Any,
                 out_dir: Path) -> Grade | None:
    """Write the grade or the error of one batch entry."""
    batch_id = pending.batch_id
    if result.type != "succeeded":
        # Errored, cancelled or expired: no grade; the SDK's result types carry no usage.
        error = getattr(getattr(result, "error", None), "error", None)
        detail = f"batch result {result.type}" + (
            f": {getattr(error, 'type', '')}: {getattr(error, 'message', '')}"
            if error is not None else "")
        append_error(out_dir, JudgeError(custom_id=request.custom_id, block=pending.block,
                                         detail=detail, batch_id=batch_id))
        return None
    message = result.message
    try:
        verdict = _verdict_of(message)
    except ValidationError as exc:
        append_error(out_dir, JudgeError(custom_id=request.custom_id, block=pending.block,
                                         detail=f"ValidationError: {exc}", batch_id=batch_id))
        return None
    return _finish(request, verdict, getattr(message, "stop_reason", None),
                   str(getattr(message, "model", None) or JUDGE_MODEL), out_dir, batch_id)


async def _collect_one(pending: PendingBatch, *, client: AsyncAnthropic, ledger: CostLedger,
                       out_dir: Path) -> list[Grade]:
    """Store, then charge, every entry of one ended batch; then release its hold; move its
    record to `batches/` last (`_archive_record`). Each step is done once across reruns: an
    entry with a grade (of this reply) or an error of this batch is not stored again. The
    batch's own charges file (`_charges_path`) says what is charged: the label is written
    there before the charge and marked charged after it; an entry is charged again only when
    its label is neither marked nor in the ledger (a crash between the charge and its mark
    leaves the label in the ledger)."""
    assert pending.batch_id is not None
    by_id = {r.custom_id: r for r in pending.requests}
    stored = ({g.custom_id for g in read_grades(out_dir) if g.block == pending.block
               and g.custom_id in by_id
               and g.reply_sha256 == by_id[g.custom_id].context.reply_sha256}
              | {e.custom_id for e in read_errors(out_dir) if e.batch_id == pending.batch_id})
    charges_path = _charges_path(out_dir, pending.batch_id)
    lines = read_models(charges_path, BatchCharge)
    charges = {c.custom_id: c.label for c in lines}
    charged = {c.custom_id for c in lines if c.charged}
    seen: set[str] = set()
    grades: list[Grade] = []
    results: Any = await client.messages.batches.results(pending.batch_id)
    async for entry in results:
        request = by_id.get(entry.custom_id)
        if request is None or entry.custom_id in seen:
            continue
        seen.add(entry.custom_id)
        if entry.custom_id not in stored:
            grade = _store_entry(pending, request, entry.result, out_dir)
            if grade is not None:
                grades.append(grade)
        if entry.result.type != "succeeded":
            continue
        label = charges.get(entry.custom_id)
        if label is None:
            label = next_attempt_label(entry.custom_id,
                                       ledger.labels(JUDGE_BLOCK) | set(charges.values()))
            charges[entry.custom_id] = label
            append_model(charges_path, BatchCharge(custom_id=entry.custom_id, label=label))
        if entry.custom_id not in charged and label not in ledger.labels(JUDGE_BLOCK):
            message = entry.result.message
            _charge(ledger, label, str(getattr(message, "model", None) or JUDGE_MODEL),
                    getattr(message, "usage", None), batch=True)
        if entry.custom_id not in charged:
            append_model(charges_path, BatchCharge(custom_id=entry.custom_id, label=label,
                                                   charged=True))
            charged.add(entry.custom_id)
    for custom_id in sorted(set(by_id) - seen - stored):
        append_error(out_dir, JudgeError(custom_id=custom_id, block=pending.block,
                                         detail="no result in the batch",
                                         batch_id=pending.batch_id))
    ledger.release_hold(pending.hold_label)
    _archive_record(out_dir, pending)
    return grades


async def collect_batch(*, client: AsyncAnthropic, ledger: CostLedger,
                        out_dir: Path) -> list[Grade] | None:
    """Collect every pending batch that has ended, inside `ledger.paid_session()`: each
    succeeded entry is graded and charged (batch price); an errored, cancelled or expired
    entry, or one without a verdict, is a JudgeError and stays ungraded; the batch's hold is
    released. A marker without a batch id is skipped. Returns the new grades, or None while
    no pending batch has ended (nothing is charged or written then)."""
    collected: list[Grade] | None = None
    for pending in read_pending(out_dir):
        if pending.batch_id is None:
            continue
        batch: Any = await client.messages.batches.retrieve(pending.batch_id)
        if batch.processing_status != "ended":
            continue
        grades = await _collect_one(pending, client=client, ledger=ledger, out_dir=out_dir)
        collected = (collected or []) + grades
    return collected
