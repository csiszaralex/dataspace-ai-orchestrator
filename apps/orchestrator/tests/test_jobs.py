import asyncio

import pytest

from orchestrator.agent import run_agent_recorded
from orchestrator.jobs import JobStore, run_job
from orchestrator.models import PipelineResponse, StageRecord, StageTrace
from orchestrator.pipeline import PipelineError
from tests.fakes import FakeLlm, FakeMcp, fake_message, text_block, tool_use_block


def _resp(trace: StageTrace, reply: str = "ok") -> PipelineResponse:
    return PipelineResponse(proposal=None, trace=trace, mode="4stage", executed=False, reply=reply)


def test_store_creates_unique_jobs_and_evicts_oldest_finished() -> None:
    store = JobStore(max_jobs=2)
    a, b = store.create("a", False), store.create("b", True)
    assert a.id != b.id and len(a.id) == 12 and b.execute is True
    assert store.get(a.id) is a and store.get("nope") is None
    a.status = "done"
    c = store.create("c", False)
    assert store.get(a.id) is None and store.get(b.id) is b and store.get(c.id) is c


async def test_run_job_done_fills_response_and_shares_trace() -> None:
    store = JobStore()
    job = store.create("hello", False)

    async def runner(message, *, llm, mcp, execute=False, trace=None):  # type: ignore[no-untyped-def]
        assert trace is job.trace and message == "hello" and execute is False
        trace.stages.append(StageRecord(name="decompose", status="ok", started_at="t"))
        return _resp(trace, "done!")

    await run_job(job, llm=object(), mcp=object(), runner=runner)
    assert job.status == "done" and job.response is not None and job.response.reply == "done!"
    assert job.finished_at is not None and job.trace.stages[0].name == "decompose"
    assert job.view().status == "done" and job.view().response is job.response


async def test_run_job_pipeline_error_and_crash_become_error_status() -> None:
    store = JobStore()
    job = store.create("x", False)

    async def failing(message, *, llm, mcp, execute=False, trace=None):  # type: ignore[no-untyped-def]
        trace.stages.append(
            StageRecord(name="decompose", status="error", started_at="t", error="LlmError: x"))
        raise PipelineError(_resp(trace, "[error] decompose: LlmError: x"))

    await run_job(job, llm=object(), mcp=object(), runner=failing)
    assert job.status == "error" and job.response is not None
    assert job.response.reply.startswith("[error] decompose") and job.response.trace is job.trace

    crash = store.create("y", False)

    async def boom(message, *, llm, mcp, execute=False, trace=None):  # type: ignore[no-untyped-def]
        raise RuntimeError("loop lost")

    await run_job(crash, llm=object(), mcp=object(), runner=boom)
    assert crash.status == "error" and crash.response is not None
    assert "RuntimeError: loop lost" in crash.response.reply


async def test_single_shot_mode_wraps_the_agent_reply() -> None:
    store = JobStore()
    job = store.create("hello", False, mode="single-shot")

    async def agent(message: str, record: StageRecord) -> str:
        return f"echo {message}"

    await run_job(job, llm=object(), mcp=object(), single_shot=agent)
    assert job.status == "done" and job.response is not None
    assert job.response.mode == "single-shot" and job.response.reply == "echo hello"
    assert [s.name for s in job.trace.stages] == ["single-shot"]
    assert job.trace.stages[0].status == "ok"
    assert job.view().mode == "single-shot"


async def test_single_shot_job_trace_carries_the_agent_calls() -> None:
    store = JobStore()
    job = store.create("hello", False, mode="single-shot")
    llm = FakeLlm()
    llm.create_queue += [
        fake_message(tool_use_block("search_catalog", {"search": "grades"}),
                     stop_reason="tool_use"),
        fake_message(text_block("found it"), stop_reason="end_turn"),
    ]
    mcp = FakeMcp([{"name": "search_catalog", "description": "", "input_schema": {}}],
                  {"search_catalog": lambda a: "{}"})

    async def agent(message: str, record: StageRecord) -> str:
        return (await run_agent_recorded(message, llm=llm, mcp=mcp, record=record)).reply

    await run_job(job, llm=object(), mcp=object(), single_shot=agent)
    assert job.status == "done" and job.response is not None
    assert job.response.reply == "found it"
    (stage,) = job.trace.stages
    assert stage.name == "single-shot" and stage.status == "ok"
    assert [c.stage for c in stage.llm_calls] == ["single_shot", "single_shot"]
    assert [(t.name, t.arguments) for t in stage.tool_calls] == [
        ("search_catalog", {"search": "grades"})]


async def test_trace_is_readable_while_running() -> None:
    store = JobStore()
    job = store.create("slow", False)
    gate = asyncio.Event()

    async def slow(message, *, llm, mcp, execute=False, trace=None):  # type: ignore[no-untyped-def]
        trace.stages.append(StageRecord(name="decompose", status="running", started_at="t"))
        await gate.wait()
        trace.stages[0].status = "ok"
        return _resp(trace)

    task = asyncio.create_task(run_job(job, llm=object(), mcp=object(), runner=slow))
    await asyncio.sleep(0)
    view = job.view()
    assert view.status == "running" and view.trace.stages[0].status == "running"
    assert view.response is None
    gate.set()
    await task
    assert job.view().status == "done"


async def test_cancelled_job_becomes_error() -> None:
    store = JobStore()
    job = store.create("hang", False)

    async def hang(message, *, llm, mcp, execute=False, trace=None):  # type: ignore[no-untyped-def]
        await asyncio.Event().wait()

    task = asyncio.create_task(run_job(job, llm=object(), mcp=object(), runner=hang))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert job.status == "error" and job.finished_at is not None


async def test_single_shot_failure_is_traced() -> None:
    store = JobStore()
    job = store.create("x", False, mode="single-shot")

    async def agent(message: str, record: StageRecord) -> str:
        raise RuntimeError("agent down")

    await run_job(job, llm=object(), mcp=object(), single_shot=agent)
    assert job.status == "error" and job.response is not None
    assert job.response.mode == "single-shot" and "RuntimeError: agent down" in job.response.reply
    stage = job.trace.stages[0]
    assert stage.status == "error" and stage.error is not None and "agent down" in stage.error

    missing = store.create("y", False, mode="single-shot")
    await run_job(missing, llm=object(), mcp=object())
    assert missing.status == "error" and missing.trace.stages[0].status == "error"
