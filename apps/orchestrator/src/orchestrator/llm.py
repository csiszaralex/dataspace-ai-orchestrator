"""Thin Claude client for the pipeline stages.

- Per-stage model selection from env, adaptive thinking everywhere.
- Structured outputs through `client.beta.messages.parse(output_format=...)`.
- Server-side refusal fallback: `fallbacks="default"` + beta `server-side-fallback-2026-07-01`
  (docs: platform.claude.com/docs/en/build-with-claude/refusals-and-fallback). The served
  model comes back in `message.model`; a `fallback` content block marks the handoff.
- Every call is appended to the caller's `calls: list[LlmCall]` (trace), also on failure —
  including when the SDK call itself raises (`pydantic.ValidationError` from the beta `parse`
  helper validating truncated/invalid JSON, or `anthropic.APIError`): recorded with
  `stop_reason=f"exception:{type(exc).__name__}"` and re-raised as `LlmError`.
- stop_reason handling:
    end_turn      -> normal
    tool_use      -> create(): returned to the caller's loop; parse(): error (no tools there)
    max_tokens    -> parse(): LlmError (output not trustworthy); create(): returned, caller stops
    refusal       -> LlmRefusal (category from stop_details) — reached only if the fallback
                     was skipped/disabled or the category has no recommended fallback
    pause_turn    -> create(): returned (caller may continue); parse(): LlmError
    anything else -> LlmError
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, fields
from typing import Any, TypeVar, cast

from anthropic import APIError, AsyncAnthropic
from pydantic import BaseModel, ValidationError

from .logging_config import get_logger
from .models import LlmCall

log = get_logger("orchestrator.llm")

T = TypeVar("T", bound=BaseModel)

SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MODELS = {
    "decompose": "claude-fable-5-2",
    "search": "claude-opus-5-5",
    "policy": "claude-fable-5-2",
    "compose": "claude-fable-5-2",
}


class LlmError(RuntimeError):
    """The model call did not yield a usable result."""


class LlmRefusal(LlmError):  # noqa: N818 -- public name, used by the agent loop and the tests
    """The model (and any fallback) declined the request."""

    def __init__(self, message: str, category: str | None) -> None:
        super().__init__(message)
        self.category = category


@dataclass(frozen=True)
class StageModels:
    decompose: str
    search: str
    policy: str
    compose: str
    single_shot: str = "claude-opus-5-5"   # the single-shot agent (agent.py), not a stage

    @classmethod
    def from_env(cls) -> StageModels:
        # ANTHROPIC_MODEL is the single-shot agent's model and does NOT override stages.
        return cls(
            **{stage: os.getenv(f"ANTHROPIC_MODEL_{stage.upper()}", default)
               for stage, default in DEFAULT_MODELS.items()},
            single_shot=os.getenv("ANTHROPIC_MODEL", cls.single_shot),
        )

    def for_stage(self, stage: str) -> str:
        if stage not in {f.name for f in fields(self)}:
            raise KeyError(f"unknown stage: {stage}")
        return str(getattr(self, stage))


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


class LlmClient:
    def __init__(
        self,
        client: AsyncAnthropic | None = None,
        models: StageModels | None = None,
        *,
        max_tokens: int | None = None,
        server_fallback: bool | None = None,
    ) -> None:
        self._client: Any = client or AsyncAnthropic()
        self.models = models or StageModels.from_env()
        self.max_tokens = max_tokens or int(os.getenv("MAX_TOKENS", "16000"))
        self.server_fallback = (
            server_fallback if server_fallback is not None
            else _env_flag("LLM_SERVER_FALLBACK", True)
        )

    # --- helpers ---------------------------------------------------------------------

    def _common_kwargs(
        self, stage: str, system: str, messages: list[dict[str, Any]]
    ) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.models.for_stage(stage),
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "thinking": {"type": "adaptive"},
        }
        if self.server_fallback:
            kwargs["fallbacks"] = "default"
            kwargs["betas"] = [SERVER_FALLBACK_BETA]
        return kwargs

    @staticmethod
    def _record(
        stage: str, requested: str, response: Any, started: float, calls: list[LlmCall]
    ) -> LlmCall:
        content = getattr(response, "content", None) or []
        fallback_used = any(getattr(b, "type", None) == "fallback" for b in content)
        usage = getattr(response, "usage", None)
        call = LlmCall(
            stage=stage,
            requested_model=requested,
            model=str(getattr(response, "model", None) or requested),
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            cache_read_input_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
            cache_creation_input_tokens=int(
                getattr(usage, "cache_creation_input_tokens", 0) or 0
            ),
            duration_ms=int((time.monotonic() - started) * 1000),
            fallback_used=fallback_used,
            stop_reason=str(getattr(response, "stop_reason", "unknown")),
        )
        calls.append(call)
        log.info(
            "[%s] %s -> stop_reason=%s in=%d out=%d %dms%s",
            stage, call.model, call.stop_reason, call.input_tokens, call.output_tokens,
            call.duration_ms, " (FALLBACK)" if fallback_used else "",
        )
        return call

    @staticmethod
    def _record_exception(
        stage: str, requested: str, exc: Exception, started: float, calls: list[LlmCall]
    ) -> None:
        call = LlmCall(
            stage=stage,
            requested_model=requested,
            model=requested,
            input_tokens=0,
            output_tokens=0,
            duration_ms=int((time.monotonic() - started) * 1000),
            fallback_used=False,
            stop_reason=f"exception:{type(exc).__name__}",
        )
        calls.append(call)
        log.warning("[%s] %s raised %s: %s", stage, requested, type(exc).__name__, exc)

    @staticmethod
    def _raise_if_refusal(response: Any, stage: str) -> None:
        if getattr(response, "stop_reason", None) == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details is not None else None
            raise LlmRefusal(f"[{stage}] model refused (category={category})", category)

    # --- public ----------------------------------------------------------------------

    async def parse(
        self,
        stage: str,
        *,
        system: str,
        messages: list[dict[str, Any]],
        output_format: type[T],
        calls: list[LlmCall],
    ) -> T:
        kwargs = self._common_kwargs(stage, system, messages)
        started = time.monotonic()
        try:
            response = await self._client.beta.messages.parse(
                output_format=output_format, **kwargs
            )
        except (ValidationError, APIError) as exc:
            self._record_exception(stage, kwargs["model"], exc, started, calls)
            raise LlmError(f"[{stage}] {type(exc).__name__}: {exc}") from exc
        self._record(stage, kwargs["model"], response, started, calls)
        self._raise_if_refusal(response, stage)
        stop = getattr(response, "stop_reason", None)
        if stop != "end_turn":
            raise LlmError(f"[{stage}] unexpected stop_reason={stop} for structured output")
        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise LlmError(f"[{stage}] no structured output in response")
        return cast(T, parsed)

    async def create(
        self,
        stage: str,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        calls: list[LlmCall],
    ) -> Any:
        kwargs = self._common_kwargs(stage, system, messages)
        started = time.monotonic()
        try:
            response = await self._client.beta.messages.create(tools=tools, **kwargs)
        except (ValidationError, APIError) as exc:
            self._record_exception(stage, kwargs["model"], exc, started, calls)
            raise LlmError(f"[{stage}] {type(exc).__name__}: {exc}") from exc
        self._record(stage, kwargs["model"], response, started, calls)
        self._raise_if_refusal(response, stage)
        return response
