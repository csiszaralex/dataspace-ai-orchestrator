"""Agentic loop: Claude + MCP tools."""

import os
import time
from typing import Any

from anthropic import Anthropic

from .logging_config import get_logger, truncate
from .mcp_client import call_tool, list_tools

log = get_logger("orchestrator.agent")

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

    log.info("=== ÚJ KÉRÉS ===")
    log.info("Felhasználói üzenet: %s", truncate(user_message, 300))

    tools = await list_tools(mcp_server_url)
    log.info("MCP eszközök betöltve (%d): %s", len(tools), ", ".join(t["name"] for t in tools))

    messages: list[Any] = [{"role": "user", "content": user_message}]

    for turn in range(1, MAX_TURNS + 1):
        log.info("--- %d. forduló: Claude hívása (model=%s) ---", turn, MODEL)
        started = time.monotonic()
        response = client.messages.create(
            model=MODEL,
            max_tokens=2048,
            system=SYSTEM_PROMPT,
            tools=tools,  # type: ignore[arg-type]
            messages=messages,
        )
        elapsed = time.monotonic() - started
        log.info(
            "Claude válasz %.2fs alatt — stop_reason=%s, input_tokens=%s, output_tokens=%s",
            elapsed,
            response.stop_reason,
            response.usage.input_tokens,
            response.usage.output_tokens,
        )

        for block in response.content:
            if block.type == "text" and block.text.strip():
                log.info("Claude szöveg: %s", truncate(block.text, 400))
            elif block.type == "tool_use":
                log.info("Claude eszközhívást kér: %s(%s)", block.name, truncate(block.input, 300))

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason != "tool_use":
            text_parts = [b.text for b in response.content if b.type == "text"]
            final = "\n".join(text_parts)
            log.info("=== KÉSZ (%d forduló) ===", turn)
            return final

        tool_results: list[dict[str, Any]] = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            log.info("→ Eszköz futtatása: %s", block.name)
            started = time.monotonic()
            try:
                output = await call_tool(mcp_server_url, block.name, block.input or {})
                elapsed = time.monotonic() - started
                log.info(
                    "← %s kész %.2fs alatt, %d karakter válasz",
                    block.name,
                    elapsed,
                    len(output),
                )
                log.debug("%s eredmény: %s", block.name, truncate(output, 800))
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    }
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("✗ %s hiba: %s", block.name, exc)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": f"[hiba] {exc}",
                        "is_error": True,
                    }
                )

        messages.append({"role": "user", "content": tool_results})

    log.warning("Elérte a maximum lépésszámot (%d).", MAX_TURNS)
    return "[hiba] Elérte a maximum lépésszámot."
