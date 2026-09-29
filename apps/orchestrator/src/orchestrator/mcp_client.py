"""MCP client wrapper: connects to the MCP server via Streamable HTTP."""

from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent

from .logging_config import get_logger

log = get_logger("orchestrator.mcp")


class ToolError(RuntimeError):
    """Raised when the MCP server reports a tool execution error (isError=True)."""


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
    async with mcp_session(server_url) as session:
        result = await session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description or "",
                "input_schema": tool.inputSchema,
            }
            for tool in result.tools
        ]


async def call_tool(server_url: str, name: str, arguments: dict[str, Any]) -> str:
    """Call a tool on the MCP server and return its text content."""
    log.debug("MCP call_tool %s args=%s", name, arguments)
    async with mcp_session(server_url) as session:
        result = await session.call_tool(name, arguments)
        parts: list[str] = []
        for block in result.content:
            if isinstance(block, TextContent):
                parts.append(block.text)
        if getattr(result, "isError", False):
            raise ToolError("\n".join(parts) or f"tool {name} failed")
        return "\n".join(parts)
