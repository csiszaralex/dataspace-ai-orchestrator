"""Regression test for F1: a ToolError raised inside call_tool must reach the caller as a
bare ToolError, not wrapped in an ExceptionGroup by the nested anyio task groups that
mcp_session (streamable_http_client + ClientSession) opens.

Reproduces the nesting with the real `mcp` package's in-memory transport (a real
ClientSession driven by a real anyio task group) instead of a network server, by
monkeypatching mcp_client.mcp_session to yield from
create_connected_server_and_client_session.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

from orchestrator import mcp_client
from orchestrator.mcp_client import ToolError


def _server() -> FastMCP:
    server = FastMCP("test")

    @server.tool()
    def failing(id: str) -> str:
        raise RuntimeError(f"Catalog API 404 on /participants/{id}")

    @server.tool()
    def echo(text: str) -> str:
        return text

    return server


@pytest.fixture
def in_memory_session(monkeypatch: pytest.MonkeyPatch) -> None:
    server = _server()

    @asynccontextmanager
    async def fake_mcp_session(server_url: str) -> AsyncIterator[object]:
        async with create_connected_server_and_client_session(server._mcp_server) as session:
            yield session

    monkeypatch.setattr(mcp_client, "mcp_session", fake_mcp_session)


async def test_call_tool_raises_bare_tool_error_not_exception_group(
    in_memory_session: None,
) -> None:
    with pytest.raises(ToolError, match="404"):
        await mcp_client.call_tool("x", "failing", {"id": "1"})

    try:
        await mcp_client.call_tool("x", "failing", {"id": "1"})
    except ToolError as exc:
        assert type(exc) is ToolError
    except BaseException as exc:  # noqa: BLE001 - we want to see exactly what leaked
        pytest.fail(f"expected a bare ToolError, got {type(exc).__name__}: {exc}")
    else:
        pytest.fail("expected ToolError to be raised")


async def test_call_tool_returns_text_on_success(in_memory_session: None) -> None:
    result = await mcp_client.call_tool("x", "echo", {"text": "hi"})
    assert result == "hi"


async def test_list_tools_returns_anthropic_format(in_memory_session: None) -> None:
    tools = await mcp_client.list_tools("x")
    names = {t["name"] for t in tools}
    assert names == {"failing", "echo"}
    for tool in tools:
        assert set(tool) == {"name", "description", "input_schema"}
