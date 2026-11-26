"""Unit tests for the single-shot agentic loop with a fake Claude client and fake MCP."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from orchestrator import agent
from orchestrator.mcp_client import ToolError


class _Block(SimpleNamespace):
    pass


def _text(text: str) -> _Block:
    return _Block(type="text", text=text)


def _tool_use(name: str, input: dict[str, Any], id: str = "tu_1") -> _Block:
    return _Block(type="tool_use", name=name, input=input, id=id)


def _response(*blocks: _Block, stop_reason: str) -> SimpleNamespace:
    return SimpleNamespace(
        content=list(blocks),
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )


class _FakeMessages:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self._responses = responses
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> SimpleNamespace:
        # `messages` is the same list object `run_agent` keeps mutating with
        # .append() across turns, so snapshot it now or every recorded call
        # would end up showing the final (post-loop) state.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self._responses.pop(0)


class _FakeAnthropic:
    instance: "_FakeAnthropic"

    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.messages = _FakeMessages(responses)


@pytest.fixture
def fake_mcp(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    calls: dict[str, Any] = {"tool_calls": []}

    async def list_tools(url: str) -> list[dict[str, Any]]:
        return [
            {"name": "validate_offering", "description": "", "input_schema": {"type": "object"}}
        ]

    async def call_tool(url: str, name: str, arguments: dict[str, Any]) -> str:
        calls["tool_calls"].append((name, arguments))
        return '{"overallStatus": "INVALID_MISSING_REQUIRED"}'

    monkeypatch.setattr(agent, "list_tools", list_tools)
    monkeypatch.setattr(agent, "call_tool", call_tool)
    return calls


def _install_claude(
    monkeypatch: pytest.MonkeyPatch, responses: list[SimpleNamespace]
) -> _FakeAnthropic:
    fake = _FakeAnthropic(responses)
    monkeypatch.setattr(agent, "Anthropic", lambda: fake)
    return fake


async def test_agent_calls_validate_offering_then_answers(
    monkeypatch: pytest.MonkeyPatch, fake_mcp: dict[str, Any]
) -> None:
    fake = _install_claude(
        monkeypatch,
        [
            _response(
                _tool_use("validate_offering", {"dataResource": {"courseName": "X"}}),
                stop_reason="tool_use",
            ),
            _response(_text("Hiányzik a tárgykód."), stop_reason="end_turn"),
        ],
    )

    reply = await agent.run_agent("Helyes ez tanulási adatként? {courseName: X}", "http://mcp")

    assert reply == "Hiányzik a tárgykód."
    assert fake_mcp["tool_calls"] == [("validate_offering", {"dataResource": {"courseName": "X"}})]
    second_call_messages = fake.messages.calls[1]["messages"]
    assert second_call_messages[-1]["role"] == "user"
    assert second_call_messages[-1]["content"][0]["type"] == "tool_result"
    assert second_call_messages[-1]["content"][0]["tool_use_id"] == "tu_1"


async def test_agent_passes_model_and_adaptive_thinking(
    monkeypatch: pytest.MonkeyPatch, fake_mcp: dict[str, Any]
) -> None:
    fake = _install_claude(monkeypatch, [_response(_text("ok"), stop_reason="end_turn")])
    await agent.run_agent("hello", "http://mcp")
    kwargs = fake.messages.calls[0]
    assert kwargs["model"] == agent.MODEL
    assert kwargs["thinking"] == {"type": "adaptive"}
    assert kwargs["max_tokens"] == agent.MAX_TOKENS


async def test_agent_stops_at_max_turns(
    monkeypatch: pytest.MonkeyPatch, fake_mcp: dict[str, Any]
) -> None:
    monkeypatch.setattr(agent, "MAX_TURNS", 2)
    _install_claude(
        monkeypatch,
        [
            _response(_tool_use("validate_offering", {}), stop_reason="tool_use"),
            _response(_tool_use("validate_offering", {}, id="tu_2"), stop_reason="tool_use"),
        ],
    )
    reply = await agent.run_agent("loop", "http://mcp")
    assert reply.startswith("[error] Reached maximum number of turns")


def test_env_is_loaded_before_agent_import() -> None:
    assert (
        "load_dotenv"
        in open(
            Path(__file__).parents[1] / "src/orchestrator/__init__.py", encoding="utf-8"
        ).read()
    )


async def test_tool_error_is_surfaced_as_is_error(
    monkeypatch: pytest.MonkeyPatch, fake_mcp: dict[str, Any]
) -> None:
    async def call_tool(url: str, name: str, arguments: dict[str, Any]) -> str:
        raise ToolError("validator unavailable")

    monkeypatch.setattr(agent, "call_tool", call_tool)

    fake = _install_claude(
        monkeypatch,
        [
            _response(
                _tool_use("validate_offering", {"dataResource": {"courseName": "X"}}),
                stop_reason="tool_use",
            ),
            _response(_text("ok"), stop_reason="end_turn"),
        ],
    )

    await agent.run_agent("hello", "http://mcp")

    second_call_messages = fake.messages.calls[1]["messages"]
    tool_result = second_call_messages[-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["is_error"] is True
    assert tool_result["content"] == "[error] validator unavailable"


def test_single_shot_agent_never_offers_write_tools() -> None:
    from orchestrator.agent import read_only_tools

    tools = [{"name": "search_catalog"}, {"name": "register_offering"},
             {"name": "validate_offering"}, {"name": "start_negotiation"}]
    assert [t["name"] for t in read_only_tools(tools)] == ["search_catalog", "validate_offering"]


# Every tool the mcp-server registers on the PDC stack (catalogue writes on, PDC configured).
PDC_STACK_TOOLS = [
    "ping", "search_catalog", "get_participant", "list_participant_offerings",
    "get_service_offering", "get_ecosystem", "get_infrastructure_service",
    "list_global_datatypes", "list_global_purposes", "list_usecases", "get_negotiation",
    "validate_offering", "register_offering", "patch_quality_score", "start_negotiation",
    "request_data_exchange", "get_exchange_result",
]


def test_single_shot_agent_offers_no_negotiation_or_exchange_tool_on_the_pdc_stack() -> None:
    from orchestrator.agent import read_only_tools
    from orchestrator.models import EXCHANGE_TOOL, WRITE_TOOLS

    offered = {t["name"] for t in read_only_tools([{"name": n} for n in PDC_STACK_TOOLS])}
    forbidden = {"get_negotiation", "get_exchange_result", EXCHANGE_TOOL} | WRITE_TOOLS
    assert offered & forbidden == set()
    assert offered == {
        "ping", "search_catalog", "get_participant", "list_participant_offerings",
        "get_service_offering", "get_ecosystem", "get_infrastructure_service",
        "list_global_datatypes", "list_global_purposes", "list_usecases", "validate_offering",
    }


async def test_tool_use_of_an_unoffered_tool_is_refused_without_an_mcp_call(
    monkeypatch: pytest.MonkeyPatch, fake_mcp: dict[str, Any]
) -> None:
    fake = _install_claude(
        monkeypatch,
        [
            _response(
                _tool_use("request_data_exchange", {"negotiationId": "n-1"}),
                stop_reason="tool_use",
            ),
            _response(_text("ok"), stop_reason="end_turn"),
        ],
    )

    await agent.run_agent("hello", "http://mcp")

    assert fake_mcp["tool_calls"] == []
    tool_result = fake.messages.calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "tu_1"
    assert tool_result["is_error"] is True
    assert "request_data_exchange" in tool_result["content"]


async def test_run_agent_passes_only_read_only_tools_to_claude(
    monkeypatch: pytest.MonkeyPatch, fake_mcp: dict[str, Any]
) -> None:
    async def list_tools(url: str) -> list[dict[str, Any]]:
        return [
            {"name": "search_catalog", "description": "", "input_schema": {"type": "object"}},
            {"name": "register_offering", "description": "", "input_schema": {"type": "object"}},
        ]

    monkeypatch.setattr(agent, "list_tools", list_tools)
    fake = _install_claude(monkeypatch, [_response(_text("ok"), stop_reason="end_turn")])
    await agent.run_agent("hello", "http://mcp")
    assert [t["name"] for t in fake.messages.calls[0]["tools"]] == ["search_catalog"]
