import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from orchestrator import main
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
    assert h.status_code == 200 and h.json() == {"status": "ok", "execute_allowed": False}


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
