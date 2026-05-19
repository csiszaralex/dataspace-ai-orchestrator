"""Agentic loop: Claude + MCP tools."""

import os

from anthropic import Anthropic

from .mcp_client import call_tool, list_tools

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-7")
MAX_TURNS = 10
SYSTEM_PROMPT = (
    "Te egy adattér-orkesztrációs ágens vagy. Használd a rendelkezésedre álló "
    "MCP eszközöket a felhasználó kérésének teljesítésére. Magyarázd el lépésről "
    "lépésre, mit csinálsz."
)


async def run_agent(user_message: str, mcp_server_url: str) -> str:
    """Run a single agentic loop turn against the user's message."""
    client = Anthropic()
    tools = await list_tools(mcp_server_url)

    messages: list[dict] = [{"role": "user", "content": user_message}]

    for _ in range(MAX_TURNS):
        response = client.messages.create(
            model=MODEL,
            max_tokens=2048,
            system=SYSTEM_PROMPT,
            tools=tools,
            messages=messages,
        )

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            text_parts = [b.text for b in response.content if b.type == "text"]
            return "\n".join(text_parts)

        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                output = await call_tool(mcp_server_url, block.name, block.input or {})
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    }
                )

        messages.append({"role": "user", "content": tool_results})

    return "[hiba] Elérte a maximum lépésszámot."
