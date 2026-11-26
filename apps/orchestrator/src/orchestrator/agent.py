"""Single-shot agentic loop: Claude + MCP tools, the evaluation baseline.

The loop's model calls go through `LlmClient.create` (stage `single_shot`, so the server-side
fallback applies as in the pipeline stages) and its tool calls through `call_recorded`; both
are recorded on the caller's StageRecord.
"""

import os
import time
from typing import Any

from pydantic import BaseModel

from .llm import LlmClient
from .logging_config import get_logger, truncate
from .mcp_client import HttpMcpTools
from .models import READ_TOOLS, SINGLE_SHOT_RECORD, StageRecord, now_stamp
from .stages import LlmLike, McpLike, call_recorded, record_tool_call, unavailable_tool_text

log = get_logger("orchestrator.agent")

# The single-shot agent is the evaluation baseline: it sees the catalogue read tools,
# `ping` and `validate_offering`, and nothing else. An allowlist, so no write, negotiation
# or exchange tool (`get_negotiation`, `request_data_exchange`, `get_exchange_result`)
# reaches it, nor any tool the mcp-server adds later.
SINGLE_SHOT_TOOLS: frozenset[str] = READ_TOOLS | {"ping", "validate_offering"}

MAX_TURNS = int(os.getenv("MAX_TURNS", "10"))
MAX_TURNS_REPLY = "[error] Reached maximum number of turns."
SYSTEM_PROMPT = (
    "You are a data space orchestration agent. Use the available MCP tools to "
    "fulfill the user's request. Explain step by step what you are doing."
)


class AgentResult(BaseModel):
    reply: str          # the text of the last model turn
    completed: bool     # False: MAX_TURNS reached without a final answer


def read_only_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tools of `tools` the single-shot agent may see: those in `SINGLE_SHOT_TOOLS`."""
    return [t for t in tools if t["name"] in SINGLE_SHOT_TOOLS]


def _text(response: Any) -> str:
    return "\n".join(b.text for b in response.content if b.type == "text")


async def _tool_result(block: Any, offered: set[str], mcp: McpLike,
                       record: StageRecord) -> dict[str, Any]:
    arguments = dict(block.input or {})
    if block.name not in offered:
        # Never forwarded: the model asked for a tool it was not offered.
        log.warning("✗ %s refused: not offered to the single-shot agent", block.name)
        text, is_error = unavailable_tool_text(block.name), True
        record_tool_call(record, block.name, arguments, text, time.monotonic(), is_error)
    else:
        log.info("→ Running tool: %s", block.name)
        text, is_error = await call_recorded(block.name, arguments, mcp, record)
        log.debug("%s result: %s", block.name, truncate(text, 800))
    result: dict[str, Any] = {"type": "tool_result", "tool_use_id": block.id, "content": text}
    if is_error:
        result["is_error"] = True
    return result


async def run_agent_recorded(user_message: str, *, llm: LlmLike, mcp: McpLike,
                             record: StageRecord) -> AgentResult:
    """Run the agentic loop against the user's message, recording its model and tool calls
    on `record`. A refusal raises LlmRefusal (from LlmClient.create)."""
    log.info("=== NEW REQUEST ===")
    log.info("User message: %s", truncate(user_message, 300))

    tools = read_only_tools(await mcp.list_tools())
    offered = {t["name"] for t in tools}
    log.info("MCP tools loaded (%d): %s", len(tools), ", ".join(t["name"] for t in tools))

    messages: list[dict[str, Any]] = [{"role": "user", "content": user_message}]
    reply = ""
    for turn in range(1, MAX_TURNS + 1):
        log.info("--- Turn %d: calling Claude ---", turn)
        response = await llm.create("single_shot", system=SYSTEM_PROMPT, messages=messages,
                                    tools=tools, calls=record.llm_calls)

        for block in response.content:
            if block.type == "text" and block.text.strip():
                log.info("Claude text: %s", truncate(block.text, 400))
            elif block.type == "tool_use":
                log.info(
                    "Claude requests tool call: %s(%s)", block.name, truncate(block.input, 300)
                )

        messages.append({"role": "assistant", "content": response.content})
        reply = _text(response)

        if response.stop_reason != "tool_use":
            if response.stop_reason != "end_turn":
                log.warning(
                    "Unexpected stop_reason=%s — returning partial text", response.stop_reason
                )
            log.info("=== DONE (%d turns) ===", turn)
            return AgentResult(reply=reply, completed=True)

        messages.append({"role": "user", "content": [
            await _tool_result(block, offered, mcp, record)
            for block in response.content if block.type == "tool_use"
        ]})

    log.warning("Reached maximum number of turns (%d).", MAX_TURNS)
    return AgentResult(reply=reply, completed=False)


async def run_agent(user_message: str, mcp_server_url: str,
                    record: StageRecord | None = None) -> str:
    """The reply of one single-shot run, or MAX_TURNS_REPLY when the turns ran out. The model
    and tool calls go to `record` (a throwaway one when none is given)."""
    if record is None:
        record = StageRecord(name=SINGLE_SHOT_RECORD, started_at=now_stamp())
    result = await run_agent_recorded(user_message, llm=LlmClient(),
                                      mcp=HttpMcpTools(mcp_server_url), record=record)
    return result.reply if result.completed else MAX_TURNS_REPLY
