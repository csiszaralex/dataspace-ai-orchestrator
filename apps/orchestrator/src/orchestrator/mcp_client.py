"""MCP client wrapper: connects to the MCP server via Streamable HTTP."""

from contextlib import asynccontextmanager
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


@asynccontextmanager
async def mcp_session(server_url: str):
    """Open an MCP session against a Streamable HTTP server."""
    async with streamablehttp_client(server_url) as (read, write, _):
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
    async with mcp_session(server_url) as session:
        result = await session.call_tool(name, arguments)
        parts: list[str] = []
        for block in result.content:
            if hasattr(block, "text"):
                parts.append(block.text)
        return "\n".join(parts)
