"""MCP client wrapper: connects to the MCP server via Streamable HTTP."""

import asyncio
import os
from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from .logging_config import get_logger

log = get_logger("orchestrator.mcp")



def _env_float(name: str, default: float) -> float:
    """Positive float from the environment; missing, empty, non-numeric or <= 0 -> default."""
    try:
        value = float(os.getenv(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


MCP_TOOL_TIMEOUT = _env_float("MCP_TOOL_TIMEOUT", 180.0)


class ToolError(RuntimeError):
    """Raised when the MCP server reports a tool execution error (isError=True)."""


def _unwrap(exc: BaseException) -> BaseException:
    """Descend into single-leaf BaseExceptionGroups (anyio TaskGroup.__aexit__ wraps any
    exception leaving a task group — mcp_session nests two of them), returning the leaf
    exception. A group with several leaves is returned unchanged."""
    while isinstance(exc, BaseExceptionGroup) and len(exc.exceptions) == 1:
        exc = exc.exceptions[0]
    return exc


@asynccontextmanager
async def mcp_session(server_url: str):
    """Open an MCP session against a Streamable HTTP server."""
    log.debug("Opening MCP session: %s", server_url)
    async with streamable_http_client(server_url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def list_tools(server_url: str) -> list[dict[str, Any]]:
    """List tools exposed by the MCP server, in Anthropic tool-use format."""
    try:
        async with mcp_session(server_url) as session:
            result = await session.list_tools()
            tools = result.tools
    except Exception as exc:  # transport / protocol failures: unwrap single-leaf groups
        raise _unwrap(exc) from exc
    return [
        {
            "name": tool.name,
            "description": tool.description or "",
            "input_schema": tool.inputSchema,
        }
        for tool in tools
    ]


async def call_tool(server_url: str, name: str, arguments: dict[str, Any]) -> str:
    """Call a tool on the MCP server and return its text content. A call exceeding
    MCP_TOOL_TIMEOUT seconds is reported as ToolError (the stages treat it like a tool failure)."""
    log.debug("MCP call_tool %s args=%s", name, arguments)
    try:
        async with asyncio.timeout(MCP_TOOL_TIMEOUT):
            async with mcp_session(server_url) as session:
                result = await session.call_tool(name, arguments)
    except TimeoutError as exc:
        raise ToolError(f"tool {name} timed out after {MCP_TOOL_TIMEOUT:g}s") from exc
    except Exception as exc:  # transport / protocol failures: unwrap single-leaf groups
        raise _unwrap(exc) from exc
    text = "\n".join(b.text for b in result.content if isinstance(b, TextContent))
    if getattr(result, "isError", False):
        raise ToolError(text or f"tool {name} failed")
    return text


class HttpMcpTools:
    """McpLike over the Streamable HTTP MCP server; caches the tool list per instance."""

    def __init__(self, server_url: str) -> None:
        self.server_url = server_url
        self._tools: list[dict[str, Any]] | None = None

    async def list_tools(self) -> list[dict[str, Any]]:
        if self._tools is None:
            self._tools = await list_tools(self.server_url)
            log.info(
                "MCP tools cached (%d): %s",
                len(self._tools),
                ", ".join(t["name"] for t in self._tools),
            )
        return self._tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        return await call_tool(self.server_url, name, arguments)
