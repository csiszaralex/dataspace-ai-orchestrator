"""Pipeline stages. Each stage is `async def run_<name>(..., record: StageRecord)`; it
appends its LLM/tool calls to the record and raises StageError on an unusable result."""

from __future__ import annotations

from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from ..models import LlmCall

T = TypeVar("T", bound=BaseModel)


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
