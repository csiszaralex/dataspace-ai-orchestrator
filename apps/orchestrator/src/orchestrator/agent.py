"""Agentic loop: Claude + MCP tools."""

import os
import time
from typing import Any

from anthropic import Anthropic

from .logging_config import get_logger, truncate
from .mcp_client import call_tool, list_tools
from .models import READ_TOOLS

log = get_logger("orchestrator.agent")

# The single-shot agent is the evaluation baseline: it sees the catalogue read tools,
# `ping` and `validate_offering`, and nothing else. An allowlist, so no write, negotiation
# or exchange tool (`get_negotiation`, `request_data_exchange`, `get_exchange_result`)
# reaches it, nor any tool the mcp-server adds later.
SINGLE_SHOT_TOOLS: frozenset[str] = READ_TOOLS | {"ping", "validate_offering"}

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
MAX_TURNS = int(os.getenv("MAX_TURNS", "10"))
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "16000"))
SYSTEM_PROMPT = (
    "You are a data space orchestration agent. Use the available MCP tools to "
    "fulfill the user's request. Explain step by step what you are doing."
)


def read_only_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tools of `tools` the single-shot agent may see: those in `SINGLE_SHOT_TOOLS`."""
    return [t for t in tools if t["name"] in SINGLE_SHOT_TOOLS]


async def run_agent(user_message: str, mcp_server_url: str) -> str:
    """Run a single agentic loop turn against the user's message."""
    client = Anthropic()

    log.info("=== NEW REQUEST ===")
    log.info("User message: %s", truncate(user_message, 300))

    tools = read_only_tools(await list_tools(mcp_server_url))
    offered = {t["name"] for t in tools}
    log.info("MCP tools loaded (%d): %s", len(tools), ", ".join(t["name"] for t in tools))

    messages: list[Any] = [{"role": "user", "content": user_message}]

    for turn in range(1, MAX_TURNS + 1):
        log.info("--- Turn %d: calling Claude (model=%s) ---", turn, MODEL)
        started = time.monotonic()
        response = client.messages.create(  # type: ignore[call-overload]
            model=MODEL,
            max_tokens=MAX_TOKENS,
            thinking={"type": "adaptive"},
            system=SYSTEM_PROMPT,
            tools=tools,  # type: ignore[arg-type]
            messages=messages,
        )
        elapsed = time.monotonic() - started
        log.info(
            "Claude response in %.2fs — stop_reason=%s, input_tokens=%s, output_tokens=%s",
            elapsed,
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )

        for block in response.content:
            if block.type == "text" and block.text.strip():
                log.info("Claude text: %s", truncate(block.text, 400))
            elif block.type == "tool_use":
                log.info(
                    "Claude requests tool call: %s(%s)", block.name, truncate(block.input, 300)
                )

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            if response.stop_reason not in ("end_turn", "tool_use"):
                log.warning(
                    "Unexpected stop_reason=%s — returning partial text", response.stop_reason
                )
            text_parts = [b.text for b in response.content if b.type == "text"]
            final = "\n".join(text_parts)
            log.info("=== DONE (%d turns) ===", turn)
            return final

        tool_results: list[dict[str, Any]] = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            if block.name not in offered:
                # Never forwarded: the model asked for a tool it was not offered.
                log.warning("✗ %s refused: not offered to the single-shot agent", block.name)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"[error] tool {block.name} is not available",
                        "is_error": True,
                    }
                )
                continue
            log.info("→ Running tool: %s", block.name)
            started = time.monotonic()
            try:
                output = await call_tool(mcp_server_url, block.name, block.input or {})
                elapsed = time.monotonic() - started
                log.info(
                    "← %s done in %.2fs, %d chars response",
                    block.name,
                    elapsed,
                    len(output),
                )
                log.debug("%s result: %s", block.name, truncate(output, 800))
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("✗ %s error: %s", block.name, exc)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"[error] {exc}",
                        "is_error": True,
                    }
                )

        messages.append({"role": "user", "content": tool_results})

    log.warning("Reached maximum number of turns (%d).", MAX_TURNS)
    return "[error] Reached maximum number of turns."
