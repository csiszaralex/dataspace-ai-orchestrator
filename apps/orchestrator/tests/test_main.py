import asyncio
import json
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator import main, pipeline
from orchestrator.contract import load_contract
from orchestrator.exchange import writes_sent
from orchestrator.jobs import Job
from orchestrator.mandate import load_mandate
from orchestrator.models import PipelineResponse, StageRecord, StageTrace
from orchestrator.pipeline import PipelineError
from tests.fakes import PRINCIPAL, FakeMcp, catalogue_read_handlers, negotiation_record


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
    assert h["mandate"]["humanApprover"] == load_mandate()["humanApprover"]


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
    async def fake_agent(message: str, url: str, record: StageRecord | None = None) -> str:
        assert record is not None and record.name == "single-shot"   # the job's own record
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


def test_execute_job_refuses_an_empty_chain(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orchestrator.models import ChainProposal

    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    job = main._jobs.create("x", False)  # noqa: SLF001
    job.status = "done"
    job.response = PipelineResponse(
        proposal=ChainProposal(chain=[], justification="none"),
        trace=job.trace, mode="4stage", executed=False, reply="r")
    r = client.post(f"/jobs/{job.id}/execute", json={"approved_steps": []})
    assert r.status_code == 409 and "empty chain" in r.json()["detail"]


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


# --- human signature and data exchange -------------------------------------------------------

STUB_URL = "http://catalog-stub:3000/v1"
EXCHANGE_MANDATE = {
    "mandateId": "m", "version": "1", "status": "active", "principal": PRINCIPAL,
    "humanApprover": "Approver (L&D lead)", "allowedCatalogueHosts": ["catalog-stub"],
    "validFrom": "2000-01-01", "validUntil": "2099-12-31",
    "allowedActions": ["start_negotiation", "request_data_exchange"],
    "prohibitedActions": ["sign_contract", "transfer_data"], "maxWritesPerRun": 6,
    "requiresHumanApproval": True,
}
HUMAN_ACTIONS = pytest.mark.parametrize("action", ["sign", "decline"])
PENDING = {"verdict": "pending", "pdcStatus": None, "reason": "waiting", "recordCount": None,
           "byteSize": None, "sample": []}


class StubWorld:
    """The catalogue stub and the PDCs behind the fake MCP server and the sign client."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, answers: list[int]) -> None:
        self.negotiation = negotiation_record()
        self.results: dict[str, dict[str, Any]] = {}
        self.answers = answers  # the catalogue's statuses for the human actions, in order
        handlers = catalogue_read_handlers(self.negotiation)
        handlers["validate_offering"] = lambda a: json.dumps({"overallStatus": "VALID"})
        handlers["request_data_exchange"] = self._request
        handlers["get_exchange_result"] = lambda a: json.dumps(
            self.results.get(a["dataExchangeId"], PENDING))
        self.mcp = FakeMcp([], {})
        for name, handler in handlers.items():
            self.mcp.add_tool(name, handler)
        monkeypatch.setattr(main, "get_mcp", lambda: self.mcp)
        monkeypatch.setattr(main, "load_mandate", lambda: EXCHANGE_MANDATE)
        monkeypatch.setattr(pipeline, "load_mandate", lambda: EXCHANGE_MANDATE)
        monkeypatch.setenv("CATALOG_API_URL", STUB_URL)
        for name in ("sign_negotiation", "decline_negotiation"):
            monkeypatch.setattr(pipeline, name, self._through_mock(getattr(pipeline, name)))

    def _through_mock(self, real: Any) -> Any:
        async def act(negotiation_id: str, signer: str, mandate: dict[str, Any]) -> Any:
            transport = httpx.MockTransport(self._human_action)
            async with httpx.AsyncClient(transport=transport) as client:
                return await real(negotiation_id, signer, mandate, client=client)
        return act

    def _request(self, arguments: dict[str, Any]) -> str:
        # FakeMcp records a call before running its handler: the first request is x0.
        sent = sum(1 for name, _ in self.mcp.calls if name == "request_data_exchange")
        return json.dumps({"dataExchangeId": f"x{sent - 1}", "contract": "http://cm/c1"})

    def _human_action(self, request: httpx.Request) -> httpx.Response:
        status = self.answers.pop(0)
        if status != 200:
            return httpx.Response(status, json={"message": "contract manager unreachable"})
        body = json.loads(request.content)
        if request.url.path.endswith("/decline"):
            self.negotiation.update(negotiationStatus="Declined", declinedBy=body["signer"])
            return httpx.Response(200, json=self.negotiation)
        self.negotiation.update(
            negotiationStatus="Signed", contract="http://cm/c1",
            signatures={"consumer": body["signer"], "provider": "Provider Ltd (simulated)"})
        return httpx.Response(200, json=self.negotiation)

    def job(self) -> Job:
        job = _finished_job()
        assert job.response is not None
        record = StageRecord(name="execute", started_at="t")
        job.response.contract = asyncio.run(load_contract("n1", self.mcp, record))
        self.mcp.calls.clear()
        return job


def _stages(view: dict[str, Any], name: str) -> list[dict[str, Any]]:
    return [s for s in view["trace"]["stages"] if s["name"] == name]


def test_new_endpoints_require_the_execute_flag(client: TestClient) -> None:
    assert client.post("/jobs/abc/sign").status_code == 403
    assert client.post("/jobs/abc/decline").status_code == 403
    assert client.post("/jobs/abc/exchange").status_code == 403
    assert client.get("/jobs/abc/exchange/x1").status_code == 403


def test_sign_and_exchange_endpoints(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[503, 200])
    assert client.post("/jobs/000000000000/sign").status_code == 404
    bare = _finished_job()
    assert client.post(f"/jobs/{bare.id}/sign").status_code == 409
    assert client.post(f"/jobs/{bare.id}/exchange").status_code == 409

    job = world.job()
    assert client.post(f"/jobs/{job.id}/exchange").status_code == 409   # not signed yet

    failed = client.post(f"/jobs/{job.id}/sign")
    assert failed.status_code == 502
    view = failed.json()
    assert view["job_id"] == job.id and view["response"]["contract"]["status"] == "SignatureReady"
    assert [s["status"] for s in _stages(view, "sign")] == ["error"]
    assert "contract manager unreachable" in _stages(view, "sign")[0]["error"]

    signed = client.post(f"/jobs/{job.id}/sign")
    assert signed.status_code == 200
    view = signed.json()
    contract = view["response"]["contract"]
    assert (contract["status"], contract["signed_by"]) == ("Signed", "Approver (L&D lead)")
    (sign,) = _stages(view, "sign")
    assert sign["status"] == "ok" and sign["llm_calls"] == []
    assert sign["output"] == {"actor": "human", "signer": "Approver (L&D lead)",
                              "negotiation_id": "n1", "status": "Signed"}
    assert not any(name.startswith("sign") for name, _ in world.mcp.calls)
    assert client.post(f"/jobs/{job.id}/sign").status_code == 409     # already signed

    for _ in range(2):
        assert client.post(f"/jobs/{job.id}/exchange").status_code == 200
    view = client.get(f"/jobs/{job.id}").json()
    assert len(_stages(view, "exchange")) == 2
    exchanges = view["response"]["exchanges"]
    assert [(e["data_exchange_id"], e["verdict"]) for e in exchanges] == [
        ("x0", "pending"), ("x1", "pending")]

    world.results["x0"] = {"verdict": "delivered", "pdcStatus": "IMPORT_SUCCESS", "reason": "",
                           "recordCount": 2, "byteSize": 80, "sample": [{"a": 1}]}
    world.mcp.calls.clear()
    refreshed = client.get(f"/jobs/{job.id}/exchange/x0")
    assert refreshed.status_code == 200
    exchanges = refreshed.json()["response"]["exchanges"]
    assert [(e["data_exchange_id"], e["verdict"]) for e in exchanges] == [
        ("x0", "delivered"), ("x1", "pending")]
    assert exchanges[0]["requested_at"] == view["response"]["exchanges"][0]["requested_at"]
    assert [name for name, _ in world.mcp.calls] == ["get_exchange_result"]
    assert client.get(f"/jobs/{job.id}/exchange/nope").status_code == 404

    assert client.get(f"/jobs/{job.id}/exchange/x0").status_code == 200
    view = client.get(f"/jobs/{job.id}/exchange/x1").json()
    refreshes = _stages(view, "exchange_refresh")
    assert [r["output"]["data_exchange_id"] for r in refreshes] == ["x0", "x1"]
    assert len(_stages(view, "exchange")) == 2


@HUMAN_ACTIONS
def test_human_action_is_refused_for_a_consumer_other_than_the_principal(
    action: str, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[200])
    job = world.job()
    assert job.response is not None and job.response.contract is not None
    job.response.contract.consumer_id = "aaaaaaaaaaaaaaaaaaaa0008"
    assert client.post(f"/jobs/{job.id}/{action}").status_code == 409
    assert world.answers == [200]


@HUMAN_ACTIONS
def test_human_action_is_refused_while_an_action_runs(
    action: str, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[200])
    job = world.job()
    job.executing = True
    assert client.post(f"/jobs/{job.id}/{action}").status_code == 409
    assert world.answers == [200]


@HUMAN_ACTIONS
def test_human_action_without_a_readable_mandate_is_503(
    action: str, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[200])
    job = world.job()

    def missing() -> dict[str, Any]:
        raise FileNotFoundError("agent mandate file not found")

    monkeypatch.setattr(main, "load_mandate", missing)
    assert client.post(f"/jobs/{job.id}/{action}").status_code == 503
    assert world.answers == [200]


def test_a_lost_sign_answer_shows_the_real_status_on_retry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[409])
    job = world.job()
    # The catalogue signed earlier but its answer never reached the orchestrator.
    world.negotiation.update(negotiationStatus="Signed", contract="http://cm/c1",
                             signatures={"consumer": "Approver (L&D lead)", "provider": "P"})
    r = client.post(f"/jobs/{job.id}/sign")
    assert r.status_code == 502
    assert r.json()["response"]["contract"]["status"] == "Signed"
    assert "409" in _stages(r.json(), "sign")[0]["error"]
    assert client.post(f"/jobs/{job.id}/exchange").status_code == 200


def test_decline_endpoint(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[500, 200])
    assert client.post("/jobs/000000000000/decline").status_code == 404
    assert client.post(f"/jobs/{_finished_job().id}/decline").status_code == 409

    job = world.job()
    assert job.response is not None
    writes_before = writes_sent(job.response)
    failed = client.post(f"/jobs/{job.id}/decline")
    assert failed.status_code == 502
    assert failed.json()["response"]["contract"]["status"] == "SignatureReady"
    assert [s["status"] for s in _stages(failed.json(), "decline")] == ["error"]

    declined = client.post(f"/jobs/{job.id}/decline")
    assert declined.status_code == 200
    view = declined.json()
    contract = view["response"]["contract"]
    assert (contract["status"], contract["signed_by"], contract["contract_url"]) == (
        "Declined", None, None)
    (decline,) = _stages(view, "decline")   # the errored record is superseded
    assert decline["status"] == "ok" and decline["llm_calls"] == []
    assert decline["output"] == {"actor": "human", "signer": "Approver (L&D lead)",
                                 "negotiation_id": "n1", "status": "Declined"}
    assert not any(name.startswith(("sign", "decline")) for name, _ in world.mcp.calls)
    assert writes_sent(job.response) == writes_before   # a human action, not a write of the agent
    for after in ("sign", "decline", "exchange"):
        assert client.post(f"/jobs/{job.id}/{after}").status_code == 409
    assert world.answers == []


def test_a_lost_decline_answer_shows_the_real_status_on_retry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "EXECUTE_ALLOWED", True)
    world = StubWorld(monkeypatch, answers=[409])
    job = world.job()
    # The catalogue declined earlier but its answer never reached the orchestrator.
    world.negotiation.update(negotiationStatus="Declined", declinedBy="Approver (L&D lead)")
    r = client.post(f"/jobs/{job.id}/decline")
    assert r.status_code == 502
    assert r.json()["response"]["contract"]["status"] == "Declined"
    assert "409" in _stages(r.json(), "decline")[0]["error"]
    assert client.post(f"/jobs/{job.id}/sign").status_code == 409
