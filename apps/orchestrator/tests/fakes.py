"""In-memory doubles shared by the stage/pipeline tests.

FakeLlm mirrors LlmClient's public surface (parse/create) and returns queued objects.
FakeMcp mirrors McpTools (list_tools/call_tool) with per-tool handlers.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, TypeVar

from pydantic import BaseModel

from orchestrator.mcp_client import ToolError
from orchestrator.models import LlmCall

T = TypeVar("T", bound=BaseModel)


def text_block(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def tool_use_block(name: str, input: dict[str, Any], id: str = "tu_1") -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", name=name, input=input, id=id)


def fallback_block(from_model: str, to_model: str) -> SimpleNamespace:
    return SimpleNamespace(
        type="fallback", **{"from": {"model": from_model}}, to={"model": to_model}
    )


def fake_message(
    *blocks: SimpleNamespace,
    stop_reason: str = "end_turn",
    model: str = "fake",
    parsed_output: Any = None,
    stop_details: Any = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        content=list(blocks),
        stop_reason=stop_reason,
        model=model,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        parsed_output=parsed_output,
        stop_details=stop_details,
    )


def _record(stage: str, calls: list[LlmCall], stop_reason: str = "end_turn") -> None:
    calls.append(
        LlmCall(stage=stage, requested_model="fake", model="fake", input_tokens=10,
                output_tokens=5, duration_ms=1, fallback_used=False, stop_reason=stop_reason)
    )


class FakeLlm:
    """Queue-driven stand-in for LlmClient."""

    def __init__(self) -> None:
        self.parse_queue: list[Any] = []
        self.create_queue: list[Any] = []
        self.parse_calls: list[dict[str, Any]] = []
        self.create_calls: list[dict[str, Any]] = []

    async def parse(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                    output_format: type[T], calls: list[LlmCall]) -> T:
        self.parse_calls.append({"stage": stage, "system": system, "messages": list(messages),
                                 "output_format": output_format})
        item = self.parse_queue.pop(0)
        if isinstance(item, Exception):
            _record(stage, calls, stop_reason=f"exception:{type(item).__name__}")
            raise item
        _record(stage, calls)
        assert isinstance(item, output_format), f"queued {type(item)} for {output_format}"
        return item

    async def create(self, stage: str, *, system: str, messages: list[dict[str, Any]],
                     tools: list[dict[str, Any]], calls: list[LlmCall]) -> Any:
        self.create_calls.append({"stage": stage, "system": system, "messages": list(messages),
                                  "tools": tools})
        item = self.create_queue.pop(0)
        if isinstance(item, Exception):
            _record(stage, calls, stop_reason=f"exception:{type(item).__name__}")
            raise item
        _record(stage, calls, stop_reason=item.stop_reason)
        return item


Handler = Callable[[dict[str, Any]], Any]


class FakeMcp:
    """Queue-free MCP double: each tool has a handler returning text or raising."""

    def __init__(self, tools: list[dict[str, Any]], handlers: dict[str, Handler]) -> None:
        self._tools = list(tools)
        self._handlers = dict(handlers)
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def add_tool(self, name: str, handler: Handler) -> None:
        self._tools.append({"name": name, "description": "", "input_schema": {"type": "object"}})
        self._handlers[name] = handler

    async def list_tools(self) -> list[dict[str, Any]]:
        return self._tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        self.calls.append((name, arguments))
        result = self._handlers[name](arguments)
        if isinstance(result, Exception):
            raise result
        return str(result)


# --- catalogue stub world for the contract, sign and exchange tests -------------------------

PRINCIPAL = "aaaaaaaaaaaaaaaaaaaa0010"
PROVIDER = "aaaaaaaaaaaaaaaaaaaa0001"
PROVIDER_OFFERING = "bbbbbbbbbbbbbbbbbbbb0001"
CONSUMER_OFFERING = "bbbbbbbbbbbbbbbbbbbb0010"
NAMES = {PROVIDER: "Provider Ltd", PRINCIPAL: "Consumer Corp",
         PROVIDER_OFFERING: "Grades API", CONSUMER_OFFERING: "Skills Dashboard"}


def negotiation_record(**overrides: Any) -> dict[str, Any]:
    """A SignatureReady negotiation shaped like the catalogue stub's record."""
    record: dict[str, Any] = {
        "_id": "n1", "provider": PROVIDER, "consumer": PRINCIPAL,
        "providerServiceOffering": PROVIDER_OFFERING, "consumerServiceOffering": CONSUMER_OFFERING,
        "purpose": "L&D", "negotiationStatus": "SignatureReady", "exchangeable": True,
        "notExchangeableReason": None, "ecosystem": "e1",
        "terms": {
            "validFrom": "2026-11-23T10:00:00Z", "validUntil": "2026-12-23T10:00:00Z",
            "maxAccess": 2,
            "policies": [{
                "description": "CAN use data",
                "permission": [{"action": "use", "target": "t", "constraint": []}],
                "prohibition": [{"action": "http://www.w3.org/ns/odrl/2/distribute",
                                 "target": "t", "constraint": []}],
            }],
        },
        "history": [
            {"status": "Requested", "at": "t", "actor": "consumer", "simulated": False},
            {"status": "Authorized", "at": "t", "actor": "provider", "simulated": True},
            {"status": "SignatureReady", "at": "t", "actor": "catalogue", "simulated": False},
        ],
        "signatures": {"consumer": "", "provider": ""}, "contract": None, "exchange": None,
    }
    record.update(overrides)
    return record


def catalogue_read_handlers(negotiation: dict[str, Any]) -> dict[str, Handler]:
    """Read tools over one negotiation; it is serialised per call, so a test may mutate it."""
    def named(key: str) -> Handler:
        def handler(a: dict[str, Any]) -> Any:
            if a["id"] not in NAMES:
                return ToolError(f"{a['id']} not found")
            return json.dumps({"_id": a["id"], key: NAMES[a["id"]]})
        return handler

    def get_negotiation(a: dict[str, Any]) -> Any:
        if a["negotiationId"] != negotiation["_id"]:
            return ToolError("negotiation not found")
        return json.dumps(negotiation)

    return {"get_negotiation": get_negotiation, "get_participant": named("legalName"),
            "get_service_offering": named("name")}
