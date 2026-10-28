import json
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from orchestrator import main
from orchestrator.jobs import Job
from orchestrator.mandate import load_mandate
from orchestrator.models import PipelineResponse, StageRecord, StageTrace
from orchestrator.pipeline import PipelineError


def _ok_response() -> PipelineResponse:
    return PipelineResponse(
        proposal=None, trace=StageTrace(), mode="4stage", executed=False, reply="hi",
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(main, "get_llm", lambda: object())
    monkeypatch.setattr(main, "get_mcp", lambda: object())
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", False)
    # `with` keeps one event loop alive across requests, so /jobs background tasks survive.
    with TestClient(main.app) as c:
        yield c


def test_chat_runs_pipeline_and_returns_response(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    async def fake_pipeline(
        message: str, *, llm: Any, mcp: Any, execute: bool = False,
    ) -> PipelineResponse:
        seen.update(message=message, execute=execute)
        return _ok_response()

    monkeypatch.setattr(main, "run_pipeline", fake_pipeline)
    r = client.post("/chat", json={"message": "hello"})
    assert r.status_code == 200
    assert r.json()["mode"] == "4stage" and r.json()["reply"] == "hi"
    assert seen == {"message": "hello", "execute": False}


def test_chat_returns_502_with_partial_trace_on_pipeline_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing(
        message: str, *, llm: Any, mcp: Any, execute: bool = False,
    ) -> PipelineResponse:
        trace = StageTrace(stages=[
            StageRecord(name="decompose", status="error", started_at="t", error="LlmError: x"),
        ])
        raise PipelineError(PipelineResponse(
            proposal=None, trace=trace, mode="4stage", executed=False,
            reply="[error] decompose: LlmError: x",
        ))

    monkeypatch.setattr(main, "run_pipeline", failing)
    r = client.post("/chat", json={"message": "hello"})
    assert r.status_code == 502
    body = r.json()
    assert body["proposal"] is None and body["trace"]["stages"][0]["status"] == "error"
    assert body["reply"].startswith("[error] decompose")


def test_chat_execute_forbidden_without_flag(client: TestClient) -> None:
    r = client.post("/chat", json={"message": "hello", "execute": True})
    assert r.status_code == 403


def test_single_shot_endpoint_and_health(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_agent(message: str, url: str) -> str:
        return f"echo {message}"

    monkeypatch.setattr(main, "run_agent", fake_agent)
    r = client.post("/chat/single-shot", json={"message": "x"})
    assert r.status_code == 200 and r.json() == {"reply": "echo x"}
    h = client.get("/health")
    assert h.status_code == 200
    h = h.json()
    assert h["status"] == "ok" and h["execute_allowed"] is False
    assert h["mandate"]["mandateId"].startswith("thesis-orchestrator")
    assert h["mandate"]["requiresHumanApproval"] is True


def test_jobs_endpoints_run_pipeline_in_background(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    async def fake_pipeline(message, *, llm, mcp, execute=False, trace=None):  # type: ignore[no-untyped-def]
        trace.stages.append(StageRecord(name="decompose", status="ok", started_at="t"))
        await asyncio.sleep(0.05)
        return PipelineResponse(
            proposal=None, trace=trace, mode="4stage", executed=False, reply="hi",
        )

    monkeypatch.setattr(main, "run_pipeline", fake_pipeline)
    r = client.post("/jobs", json={"message": "hello"})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    assert r.json()["status"] == "running" and len(job_id) == 12
    for _ in range(50):
        view = client.get(f"/jobs/{job_id}").json()
        if view["status"] != "running":
            break
        time.sleep(0.02)
    assert view["status"] == "done" and view["response"]["reply"] == "hi"
    assert view["trace"]["stages"][0]["name"] == "decompose" and view["message"] == "hello"
    assert client.get("/jobs/000000000000").status_code == 404


def test_jobs_execute_flag_requires_env(client: TestClient) -> None:
    assert client.post("/jobs", json={"message": "x", "execute": True}).status_code == 403


def test_jobs_single_shot_mode_wraps_agent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_agent(message: str, url: str) -> str:
        return f"echo {message}"

    monkeypatch.setattr(main, "run_agent", fake_agent)
    r = client.post("/jobs", json={"message": "x", "mode": "single-shot"})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    for _ in range(50):
        view = client.get(f"/jobs/{job_id}").json()
        if view["status"] != "running":
            break
        time.sleep(0.02)
    assert view["status"] == "done" and view["mode"] == "single-shot"
    assert view["response"]["reply"] == "echo x"


def test_execute_job_requires_flag_and_finished_proposal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert client.post("/jobs/abc/execute", json={"approved_steps": [0]}).status_code == 403
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    assert client.post("/jobs/abc/execute", json={"approved_steps": [0]}).status_code == 404
    job = main._jobs.create("x", False)  # noqa: SLF001
    job.status = "done"
    job.response = PipelineResponse(
        proposal=None, trace=job.trace, mode="4stage", executed=False, reply="r",
    )
    assert client.post(f"/jobs/{job.id}/execute", json={"approved_steps": [0]}).status_code == 409


def test_execute_job_runs_execute_proposal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestrator.models import ChainLink, ChainProposal, ExecutionResult

    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    job = main._jobs.create("x", False)  # noqa: SLF001
    job.status = "done"
    job.response = PipelineResponse(
        proposal=ChainProposal(
            chain=[ChainLink(layer_role="data_source", candidate_id="a", name="A", why="w")],
            justification="j"),
        trace=job.trace, mode="4stage", executed=False, reply="r")
    seen: dict[str, object] = {}

    async def fake_execute(response, *, mcp, approved, mandate=None):  # type: ignore[no-untyped-def]
        seen["approved"] = approved
        response.executed = True
        response.execution = [ExecutionResult(
            step=0, tool="register_offering", arguments={}, status="done", detail="ok")]
        return response

    monkeypatch.setattr(main, "execute_proposal", fake_execute)
    r = client.post(f"/jobs/{job.id}/execute", json={"approved_steps": [0, 2]})
    assert r.status_code == 200 and seen["approved"] == {0, 2}
    body = r.json()["response"]
    assert body["executed"] is True and body["execution"][0]["status"] == "done"
    assert client.post(f"/jobs/{job.id}/execute", json={"approved_steps": [0]}).status_code == 409


def test_execute_allowed_on_errored_job_with_proposal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestrator.models import ExecutionResult

    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    job = _finished_job()
    job.status = "error"

    async def fake_execute(response, *, mcp, approved, mandate=None):  # type: ignore[no-untyped-def]
        response.executed = True
        response.execution = [ExecutionResult(
            step=0, tool="register_offering", arguments={}, status="done", detail="ok")]
        return response

    monkeypatch.setattr(main, "execute_proposal", fake_execute)
    r = client.post(f"/jobs/{job.id}/execute", json={"approved_steps": [0]})
    assert r.status_code == 200
    assert r.json()["status"] == "error" and r.json()["response"]["executed"] is True


def _finished_job() -> Job:
    from orchestrator.models import ChainLink, ChainProposal, PlannedWrite

    job = main._jobs.create("x", False)  # noqa: SLF001
    job.status = "done"
    job.response = PipelineResponse(
        proposal=ChainProposal(
            chain=[ChainLink(layer_role="data_source", candidate_id="a", name="A", why="w")],
            justification="j",
            negotiation_plan=[PlannedWrite(tool="register_offering",
                                           arguments={"name": "n", "description": "d"})]),
        trace=job.trace, mode="4stage", executed=False, reply="r")
    return job


def test_execute_job_guard_rejects_while_executing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    job = _finished_job()
    job.executing = True
    called: list[bool] = []

    async def fake_execute(response, *, mcp, approved, mandate=None):  # type: ignore[no-untyped-def]
        called.append(True)
        return response

    monkeypatch.setattr(main, "execute_proposal", fake_execute)
    assert client.post(f"/jobs/{job.id}/execute", json={"approved_steps": [0]}).status_code == 409
    assert called == []


def test_execute_job_failure_is_502_jobview_and_retryable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.fakes import FakeMcp

    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    monkeypatch.setattr(main, "get_mcp", lambda: FakeMcp(
        [{"name": "validate_offering", "description": "", "input_schema": {}}],
        {"validate_offering": lambda a: json.dumps({"overallStatus": "VALID"})}))
    job = _finished_job()
    for _ in range(2):
        r = client.post(f"/jobs/{job.id}/execute", json={"approved_steps": [0]})
        assert r.status_code == 502
        body = r.json()
        assert body["job_id"] == job.id and body["status"] == "done"
        last = body["trace"]["stages"][-1]
        assert last["name"] == "execute" and last["status"] == "error"
        assert [s["name"] for s in body["trace"]["stages"]].count("execute") == 1
    assert job.executing is False


def test_health_reports_missing_mandate_file(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Any,
) -> None:
    monkeypatch.setenv("AGENT_MANDATE_FILE", str(tmp_path / "nope.json"))
    load_mandate.cache_clear()
    try:
        r = client.get("/health")
        assert r.status_code == 200 and "error" in r.json()["mandate"]
    finally:
        load_mandate.cache_clear()
