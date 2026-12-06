from typing import Any

import httpx
import pytest
from orchestrator.testing import FakeMcp

from evalkit.preflight import PreflightError, preflight

VALIDATOR = "http://validator.test:8100"
STUB = "http://stub.test:8200/v1"
NEED = {"register_offering"}


def _tools(*names: str) -> list[dict[str, Any]]:
    return [{"name": n, "description": "", "input_schema": {"type": "object"}} for n in names]


def _stack(*, validator: Any = None, stub: Any = None) -> httpx.MockTransport:
    """A healthy stack unless a route is overridden: a response, or an exception to raise."""
    routes: dict[str, Any] = {
        "http://validator.test:8100/health": httpx.Response(
            200, json={"status": "ok", "ai_enabled": False}),
        "http://stub.test:8200/health": httpx.Response(
            200, json={"status": "ok", "records": {"serviceofferings": 3}}),
    }
    if validator is not None:
        routes["http://validator.test:8100/health"] = validator
    if stub is not None:
        routes["http://stub.test:8200/health"] = stub

    def handle(request: httpx.Request) -> httpx.Response:
        answer = routes.get(str(request.url))
        if answer is None:
            return httpx.Response(404)
        if isinstance(answer, Exception):
            raise answer
        assert isinstance(answer, httpx.Response)
        return answer

    return httpx.MockTransport(handle)


async def _preflight(transport: httpx.MockTransport, mcp: FakeMcp | None = None) -> None:
    mcp = mcp if mcp is not None else FakeMcp(_tools("search_catalog", "register_offering"), {})
    await preflight(mcp, validator_url=VALIDATOR, stub_url=STUB, need=NEED, transport=transport)


async def test_preflight_passes_on_a_healthy_stub_stack() -> None:
    await _preflight(_stack())


async def test_preflight_accepts_a_trailing_slash_on_the_urls() -> None:
    mcp = FakeMcp(_tools("register_offering"), {})
    await preflight(mcp, validator_url=VALIDATOR + "/", stub_url=STUB + "/", need=NEED,
                    transport=_stack())


async def test_unreachable_validator_is_refused() -> None:
    down = httpx.ConnectError("connection refused")
    with pytest.raises(PreflightError, match="validator"):
        await _preflight(_stack(validator=down))


async def test_validator_answering_an_error_status_is_refused() -> None:
    with pytest.raises(PreflightError, match="validator"):
        await _preflight(_stack(validator=httpx.Response(500)))


async def test_validator_with_the_ai_layer_on_is_refused() -> None:
    on = httpx.Response(200, json={"status": "ok", "ai_enabled": True})
    with pytest.raises(PreflightError, match="ai_enabled"):
        await _preflight(_stack(validator=on))


async def test_validator_without_an_ai_flag_is_refused() -> None:
    silent = httpx.Response(200, json={"status": "ok"})
    with pytest.raises(PreflightError, match="ai_enabled"):
        await _preflight(_stack(validator=silent))


async def test_unreachable_stub_is_refused() -> None:
    with pytest.raises(PreflightError, match="stub"):
        await _preflight(_stack(stub=httpx.ConnectError("connection refused")))


async def test_stub_health_is_read_at_the_server_root() -> None:
    # /health is not under /v1: a stub that only answered /v1/health would be refused.
    seen: list[str] = []
    healthy = _stack()

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return healthy.handle_request(request)

    await _preflight(httpx.MockTransport(handle))
    assert "http://stub.test:8200/health" in seen


async def test_missing_tool_is_refused_by_name() -> None:
    mcp = FakeMcp(_tools("search_catalog"), {})
    with pytest.raises(PreflightError, match="register_offering"):
        await _preflight(_stack(), mcp)


async def test_unreadable_tool_list_is_refused() -> None:
    class DownMcp(FakeMcp):
        async def list_tools(self) -> list[dict[str, Any]]:
            raise httpx.ConnectError("mcp-server down")

    with pytest.raises(PreflightError, match="MCP"):
        await _preflight(_stack(), DownMcp([], {}))


async def test_a_stub_health_without_record_counts_is_refused() -> None:
    other = httpx.Response(200, json={"status": "ok"})
    with pytest.raises(PreflightError, match="not the catalogue stub"):
        await _preflight(_stack(stub=other))
