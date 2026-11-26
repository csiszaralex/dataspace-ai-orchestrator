"""Unit tests for the single-shot agentic loop with the fake LLM and the fake MCP."""

from pathlib import Path
from typing import Any

import pytest

from orchestrator import agent
from orchestrator.agent import MAX_TURNS_REPLY, SYSTEM_PROMPT, run_agent, run_agent_recorded
from orchestrator.mcp_client import ToolError
from orchestrator.models import StageRecord
from tests.fakes import FakeLlm, FakeMcp, fake_message, text_block, tool_use_block

VALIDATE = {"name": "validate_offering", "description": "", "input_schema": {"type": "object"}}


def _mcp(handler: Any = lambda a: '{"overallStatus": "INVALID_MISSING_REQUIRED"}') -> FakeMcp:
    return FakeMcp([VALIDATE], {"validate_offering": handler})


def _record() -> StageRecord:
    return StageRecord(name="single-shot", started_at="t")


def _llm(*responses: Any) -> FakeLlm:
    llm = FakeLlm()
    llm.create_queue += list(responses)
    return llm


async def test_agent_calls_validate_offering_then_answers() -> None:
    llm = _llm(
        fake_message(tool_use_block("validate_offering", {"dataResource": {"courseName": "X"}}),
                     stop_reason="tool_use"),
        fake_message(text_block("Hiányzik a tárgykód."), stop_reason="end_turn"),
    )
    mcp = _mcp()

    result = await run_agent_recorded("Helyes ez tanulási adatként? {courseName: X}",
                                      llm=llm, mcp=mcp, record=_record())

    assert result.reply == "Hiányzik a tárgykód." and result.completed is True
    assert mcp.calls == [("validate_offering", {"dataResource": {"courseName": "X"}})]
    second_call_messages = llm.create_calls[1]["messages"]
    assert second_call_messages[-1]["role"] == "user"
    assert second_call_messages[-1]["content"][0]["type"] == "tool_result"
    assert second_call_messages[-1]["content"][0]["tool_use_id"] == "tu_1"


async def test_agent_calls_the_model_through_the_single_shot_stage() -> None:
    # The model, adaptive thinking and max_tokens of this stage come from LlmClient
    # (test_llm.py::test_stage_models_single_shot_comes_from_anthropic_model).
    llm = _llm(fake_message(text_block("ok")))
    await run_agent_recorded("hello", llm=llm, mcp=_mcp(), record=_record())
    (call,) = llm.create_calls
    assert call["stage"] == "single_shot" and call["system"] == SYSTEM_PROMPT
    assert call["messages"] == [{"role": "user", "content": "hello"}]


async def test_agent_records_model_and_tool_calls() -> None:
    llm = _llm(
        fake_message(tool_use_block("validate_offering", {"a": 1}),
                     tool_use_block("validate_offering", {"b": 2}, id="tu_2"),
                     stop_reason="tool_use"),
        fake_message(tool_use_block("validate_offering", {"c": 3}, id="tu_3"),
                     stop_reason="tool_use"),
        fake_message(text_block("done"), stop_reason="end_turn"),
    )
    record = _record()

    await run_agent_recorded("hello", llm=llm, mcp=_mcp(), record=record)

    assert [c.stage for c in record.llm_calls] == ["single_shot"] * 3
    assert [(t.name, t.arguments, t.is_error) for t in record.tool_calls] == [
        ("validate_offering", {"a": 1}, False),
        ("validate_offering", {"b": 2}, False),
        ("validate_offering", {"c": 3}, False),
    ]


async def test_agent_reports_max_turns_as_not_completed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent, "MAX_TURNS", 2)

    def looping() -> FakeLlm:
        return _llm(
            fake_message(tool_use_block("validate_offering", {}), stop_reason="tool_use"),
            fake_message(tool_use_block("validate_offering", {}, id="tu_2"),
                         stop_reason="tool_use"),
        )

    result = await run_agent_recorded("loop", llm=looping(), mcp=_mcp(), record=_record())
    assert result.completed is False

    monkeypatch.setattr(agent, "LlmClient", looping)
    monkeypatch.setattr(agent, "HttpMcpTools", lambda url: _mcp())
    assert await run_agent("loop", "http://mcp") == MAX_TURNS_REPLY


async def test_run_agent_returns_the_reply_and_fills_the_given_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    urls: list[str] = []

    def mcp_for(url: str) -> FakeMcp:
        urls.append(url)
        return _mcp()

    monkeypatch.setattr(agent, "LlmClient", lambda: _llm(fake_message(text_block("ok"))))
    monkeypatch.setattr(agent, "HttpMcpTools", mcp_for)
    record = _record()
    assert await run_agent("hello", "http://mcp", record) == "ok"
    assert urls == ["http://mcp"] and [c.stage for c in record.llm_calls] == ["single_shot"]


def test_env_is_loaded_before_agent_import() -> None:
    assert (
        "load_dotenv"
        in open(
            Path(__file__).parents[1] / "src/orchestrator/__init__.py", encoding="utf-8"
        ).read()
    )


async def test_tool_error_is_surfaced_as_is_error() -> None:
    llm = _llm(
        fake_message(tool_use_block("validate_offering", {"dataResource": {"courseName": "X"}}),
                     stop_reason="tool_use"),
        fake_message(text_block("ok"), stop_reason="end_turn"),
    )
    record = _record()

    await run_agent_recorded("hello", llm=llm,
                             mcp=_mcp(lambda a: ToolError("validator unavailable")),
                             record=record)

    tool_result = llm.create_calls[1]["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["is_error"] is True
    assert tool_result["content"] == "[error] validator unavailable"
    assert record.tool_calls[0].is_error is True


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


def _unoffered_tool_use() -> FakeLlm:
    return _llm(
        fake_message(tool_use_block("request_data_exchange", {"negotiationId": "n-1"}),
                     stop_reason="tool_use"),
        fake_message(text_block("ok"), stop_reason="end_turn"),
    )


async def test_tool_use_of_an_unoffered_tool_is_refused_without_an_mcp_call() -> None:
    llm, mcp = _unoffered_tool_use(), _mcp()
    mcp.add_tool("request_data_exchange", lambda a: "must not be called")

    await run_agent_recorded("hello", llm=llm, mcp=mcp, record=_record())

    assert mcp.calls == []
    tool_result = llm.create_calls[1]["messages"][-1]["content"][0]
    assert tool_result == {
        "type": "tool_result", "tool_use_id": "tu_1",
        "content": "[error] tool request_data_exchange is not available", "is_error": True,
    }


async def test_refused_tool_is_recorded_as_error_tool_call() -> None:
    record = _record()
    await run_agent_recorded("hello", llm=_unoffered_tool_use(), mcp=_mcp(), record=record)
    (call,) = record.tool_calls
    assert (call.name, call.arguments, call.is_error) == (
        "request_data_exchange", {"negotiationId": "n-1"}, True)
    assert call.result_preview == "[error] tool request_data_exchange is not available"


async def test_run_agent_passes_only_read_only_tools_to_claude() -> None:
    mcp = FakeMcp([
        {"name": "search_catalog", "description": "", "input_schema": {"type": "object"}},
        {"name": "register_offering", "description": "", "input_schema": {"type": "object"}},
    ], {})
    llm = _llm(fake_message(text_block("ok")))
    await run_agent_recorded("hello", llm=llm, mcp=mcp, record=_record())
    assert [t["name"] for t in llm.create_calls[0]["tools"]] == ["search_catalog"]
