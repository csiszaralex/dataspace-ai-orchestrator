"""In-memory job store for the asynchronous /jobs API (the web-ui polls the live
StageTrace instead of holding one long request open)."""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from .logging_config import get_logger
from .models import (
    SINGLE_SHOT_RECORD,
    JobStatus,
    JobView,
    PipelineResponse,
    StageRecord,
    StageTrace,
    now_stamp,
)
from .pipeline import PipelineError, run_pipeline

log = get_logger("orchestrator.jobs")

Runner = Callable[..., Awaitable[PipelineResponse]]
# The single-shot runner gets the job's `single-shot` record and fills it with its model and
# tool calls (agent.run_agent).
SingleShot = Callable[[str, StageRecord], Awaitable[str]]
Mode = Literal["4stage", "single-shot"]


@dataclass
class Job:
    id: str
    message: str
    execute: bool
    created_at: str
    mode: Mode = "4stage"
    status: JobStatus = "running"
    finished_at: str | None = None
    trace: StageTrace = field(default_factory=StageTrace)
    response: PipelineResponse | None = None
    task: asyncio.Task[None] | None = None
    executing: bool = False

    def view(self) -> JobView:
        return JobView(job_id=self.id, status=self.status, created_at=self.created_at,
                       finished_at=self.finished_at, message=self.message, execute=self.execute,
                       mode=self.mode, trace=self.trace, response=self.response)


class JobStore:
    def __init__(self, max_jobs: int = 50) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._max = max_jobs

    def create(self, message: str, execute: bool, mode: Mode = "4stage") -> Job:
        job = Job(id=uuid.uuid4().hex[:12], message=message, execute=execute,
                  created_at=now_stamp(), mode=mode)
        self._jobs[job.id] = job
        while len(self._jobs) > self._max:
            oldest_done = next((k for k, j in self._jobs.items() if j.status != "running"), None)
            if oldest_done is None:
                break
            del self._jobs[oldest_done]
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)


async def _run_single_shot(job: Job, single_shot: SingleShot) -> PipelineResponse:
    record = StageRecord(name=SINGLE_SHOT_RECORD, started_at=now_stamp())
    job.trace.stages.append(record)
    started = time.monotonic()
    try:
        reply = await single_shot(job.message, record)
    except Exception as exc:
        record.status, record.error = "error", f"{type(exc).__name__}: {exc}"
        record.duration_ms = int((time.monotonic() - started) * 1000)
        raise
    record.status, record.duration_ms = "ok", int((time.monotonic() - started) * 1000)
    return PipelineResponse(proposal=None, trace=job.trace, mode="single-shot", executed=False,
                            reply=reply)


async def run_job(job: Job, *, llm: Any, mcp: Any, runner: Runner = run_pipeline,
                  single_shot: SingleShot | None = None) -> None:
    try:
        if job.mode == "single-shot":
            if single_shot is None:
                job.trace.stages.append(StageRecord(
                    name=SINGLE_SHOT_RECORD, status="error", started_at=now_stamp(),
                    error="RuntimeError: single-shot runner not configured"))
                raise RuntimeError("single-shot runner not configured")
            job.response = await _run_single_shot(job, single_shot)
        else:
            job.response = await runner(job.message, llm=llm, mcp=mcp, execute=job.execute,
                                        trace=job.trace)
        job.status = "done"
    except PipelineError as exc:
        job.response, job.status = exc.response, "error"
    except asyncio.CancelledError:
        job.status = "error"
        job.response = job.response or PipelineResponse(
            proposal=None, trace=job.trace, mode=job.mode, executed=False,
            reply="[error] cancelled")
        raise
    except Exception as exc:
        log.exception("job %s crashed", job.id)
        job.response = PipelineResponse(proposal=None, trace=job.trace, mode=job.mode,
                                        executed=False,
                                        reply=f"[error] {type(exc).__name__}: {exc}")
        job.status = "error"
    finally:
        job.finished_at = now_stamp()
