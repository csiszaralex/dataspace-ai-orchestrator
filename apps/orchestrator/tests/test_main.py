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
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(main, "get_llm", lambda: object())
    monkeypatch.setattr(main, "get_mcp", lambda: object())
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", False)
    return TestClient(main.app)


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
