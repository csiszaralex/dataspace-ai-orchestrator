"""Pipeline stages. Each stage is `async def run_<name>(..., record: StageRecord)`; it
appends its LLM/tool calls to the record and raises StageError on an unusable result."""

from __future__ import annotations

import time
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from ..logging_config import get_logger, truncate
from ..mcp_client import ToolError
from ..models import LlmCall, StageRecord, ToolCall

T = TypeVar("T", bound=BaseModel)

log = get_logger("orchestrator.stages")


class StageError(RuntimeError):
    """A stage could not produce a valid output; the pipeline stops here."""


class LlmLike(Protocol):
    async def parse(
        self,
        stage: str,
        *,
        system: str,
        messages: list[dict[str, Any]],
        output_format: type[T],
        calls: list[LlmCall],
    ) -> T: ...

    async def create(
        self,
        stage: str,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        calls: list[LlmCall],
    ) -> Any: ...


class McpLike(Protocol):
    async def list_tools(self) -> list[dict[str, Any]]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str: ...


def unavailable_tool_text(name: str) -> str:
    """The tool result for a tool use of a tool the loop did not offer (never forwarded)."""
    return f"[error] tool {name} is not available"


async def call_recorded(name: str, arguments: dict[str, Any], mcp: McpLike, record: StageRecord,
                        ) -> tuple[str, bool]:
    """Call a tool, record it, return (text, is_error). Nothing propagates: a ToolError, a
    transport failure or a timeout all become an is_error record (UNAVAILABLE downstream)."""
    started = time.monotonic()
    try:
        text, is_error = await mcp.call_tool(name, arguments), False
    except ToolError as exc:
        text, is_error = f"[error] {exc}", True
    except Exception as exc:
        log.warning("tool %s raised %s: %s", name, type(exc).__name__, exc)
        text, is_error = f"[error] {type(exc).__name__}: {exc}", True
    record_tool_call(record, name, arguments, text, started, is_error)
    return text, is_error


def record_tool_call(record: StageRecord, name: str, arguments: dict[str, Any], text: str,
                     started: float, is_error: bool) -> None:
    """Append one ToolCall to `record`; `started` is the call's `time.monotonic()` start."""
    record.tool_calls.append(ToolCall(
        name=name, arguments=arguments, result_preview=truncate(text, 300),
        duration_ms=int((time.monotonic() - started) * 1000), is_error=is_error,
    ))
