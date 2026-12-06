"""LlmClient against a fake AsyncAnthropic: stop_reason branches, fallback flag, per-stage
models."""

from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from anthropic import APIConnectionError
from pydantic import BaseModel, ValidationError

from orchestrator.llm import LlmClient, LlmError, LlmRefusal, StageModels
from orchestrator.models import LlmCall
from tests.fakes import fake_message, fallback_block, text_block


class Out(BaseModel):
    answer: str


class _Messages:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = responses
        self.parse_calls: list[dict[str, Any]] = []
        self.create_calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> Any:
        self.parse_calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def create(self, **kwargs: Any) -> Any:
        self.create_calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _client(responses: list[Any]) -> SimpleNamespace:
    msgs = _Messages(responses)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs))


def _models() -> StageModels:
    return StageModels(decompose="m-dec", search="m-search", policy="m-pol", compose="m-comp")


async def test_parse_returns_parsed_output_and_records_call() -> None:
    fake = _client([fake_message(text_block("{}"), parsed_output=Out(answer="x"), model="m-dec")])
    llm = LlmClient(fake, _models(), max_tokens=123, server_fallback=True)
    calls: list[LlmCall] = []
    out = await llm.parse("decompose", system="s", messages=[{"role": "user", "content": "u"}],
                          output_format=Out, calls=calls)
    assert out == Out(answer="x")
    kw = fake.beta.messages.parse_calls[0]
    assert kw["model"] == "m-dec" and kw["max_tokens"] == 123
    assert kw["thinking"] == {"type": "adaptive"} and kw["output_format"] is Out
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert calls[0].stage == "decompose" and calls[0].fallback_used is False
    assert calls[0].input_tokens == 10 and calls[0].stop_reason == "end_turn"


async def test_parse_without_server_fallback_omits_beta() -> None:
    fake = _client([fake_message(parsed_output=Out(answer="x"))])
    llm = LlmClient(fake, _models(), server_fallback=False)
    await llm.parse("policy", system="s", messages=[], output_format=Out, calls=[])
    kw = fake.beta.messages.parse_calls[0]
    assert "fallbacks" not in kw and "betas" not in kw


async def test_parse_refusal_raises_llm_refusal_with_category() -> None:
    fake = _client(
        [fake_message(stop_reason="refusal", stop_details=SimpleNamespace(category="cyber"))]
    )
    llm = LlmClient(fake, _models())
    calls: list[LlmCall] = []
    with pytest.raises(LlmRefusal) as exc:
        await llm.parse("compose", system="s", messages=[], output_format=Out, calls=calls)
    assert exc.value.category == "cyber"
    assert calls[0].stop_reason == "refusal"  # recorded even on failure


async def test_parse_max_tokens_raises_llm_error() -> None:
    fake = _client([fake_message(stop_reason="max_tokens")])
    llm = LlmClient(fake, _models())
    with pytest.raises(LlmError, match="max_tokens"):
        await llm.parse("compose", system="s", messages=[], output_format=Out, calls=[])


async def test_parse_missing_parsed_output_raises_llm_error() -> None:
    fake = _client([fake_message(text_block("not json"), parsed_output=None)])
    llm = LlmClient(fake, _models())
    with pytest.raises(LlmError, match="no structured output"):
        await llm.parse("compose", system="s", messages=[], output_format=Out, calls=[])


async def test_fallback_block_marks_call_as_fallback() -> None:
    fake = _client([fake_message(fallback_block("m-comp", "claude-opus-4-8"), text_block("{}"),
                                 parsed_output=Out(answer="x"), model="claude-opus-4-8")])
    llm = LlmClient(fake, _models())
    calls: list[LlmCall] = []
    await llm.parse("compose", system="s", messages=[], output_format=Out, calls=calls)
    assert calls[0].fallback_used is True
    assert calls[0].requested_model == "m-comp" and calls[0].model == "claude-opus-4-8"


async def test_create_passes_tools_and_returns_raw_message_on_tool_use() -> None:
    msg = fake_message(text_block("thinking"), stop_reason="tool_use", model="m-search")
    fake = _client([msg])
    llm = LlmClient(fake, _models())
    calls: list[LlmCall] = []
    out = await llm.create("search", system="s", messages=[], tools=[{"name": "t"}], calls=calls)
    assert out is msg
    kw = fake.beta.messages.create_calls[0]
    assert kw["tools"] == [{"name": "t"}] and kw["model"] == "m-search"
    assert calls[0].stop_reason == "tool_use"


async def test_create_refusal_raises_but_max_tokens_returns() -> None:
    fake = _client([fake_message(stop_reason="refusal", stop_details=None),
                    fake_message(stop_reason="max_tokens")])
    llm = LlmClient(fake, _models())
    with pytest.raises(LlmRefusal):
        await llm.create("search", system="s", messages=[], tools=[], calls=[])
    out = await llm.create("search", system="s", messages=[], tools=[], calls=[])
    assert out.stop_reason == "max_tokens"


async def test_parse_sdk_validation_error_is_recorded_and_wrapped() -> None:
    try:
        Out.model_validate_json("not json")
    except ValidationError as err:
        validation_error = err
    fake = _client([validation_error])
    llm = LlmClient(fake, _models())
    calls: list[LlmCall] = []
    with pytest.raises(LlmError):
        await llm.parse("compose", system="s", messages=[], output_format=Out, calls=calls)
    assert len(calls) == 1
    assert calls[0].stop_reason == "exception:ValidationError"
    assert calls[0].requested_model == "m-comp" and calls[0].model == "m-comp"


async def test_create_sdk_api_error_is_recorded_and_wrapped() -> None:
    exc = APIConnectionError(request=httpx.Request("POST", "http://x"))
    fake = _client([exc])
    llm = LlmClient(fake, _models())
    calls: list[LlmCall] = []
    with pytest.raises(LlmError):
        await llm.create("search", system="s", messages=[], tools=[], calls=calls)
    assert len(calls) == 1
    assert calls[0].stop_reason == "exception:APIConnectionError"
    assert calls[0].requested_model == "m-search" and calls[0].model == "m-search"


def test_record_stores_cache_token_counts() -> None:
    calls: list[LlmCall] = []
    with_cache = SimpleNamespace(
        model="m", stop_reason="end_turn", content=[],
        usage=SimpleNamespace(
            input_tokens=10, output_tokens=5,
            cache_read_input_tokens=300, cache_creation_input_tokens=40,
        ),
    )
    call = LlmClient._record("search", "m", with_cache, 0.0, calls)
    assert (call.input_tokens, call.output_tokens) == (10, 5)
    assert (call.cache_read_input_tokens, call.cache_creation_input_tokens) == (300, 40)

    without_cache = SimpleNamespace(
        model="m", stop_reason="end_turn", content=[],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )
    call = LlmClient._record("search", "m", without_cache, 0.0, calls)
    assert (call.cache_read_input_tokens, call.cache_creation_input_tokens) == (0, 0)


def test_stage_models_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("ANTHROPIC_MODEL_DECOMPOSE", "ANTHROPIC_MODEL_SEARCH",
                "ANTHROPIC_MODEL_POLICY", "ANTHROPIC_MODEL_COMPOSE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-opus-5-5")  # must NOT leak into stages
    models = StageModels.from_env()
    assert models.decompose == "claude-fable-5-2" and models.search == "claude-opus-5-5"
    assert models.policy == "claude-fable-5-2" and models.compose == "claude-fable-5-2"
    monkeypatch.setenv("ANTHROPIC_MODEL_SEARCH", "claude-sonnet-5-5")
    assert StageModels.from_env().for_stage("search") == "claude-sonnet-5-5"
    with pytest.raises(KeyError):
        models.for_stage("execute")


async def test_stage_models_single_shot_comes_from_anthropic_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    assert StageModels.from_env().for_stage("single_shot") == "claude-opus-5-5"
    monkeypatch.setenv("ANTHROPIC_MODEL", "m-single")
    models = StageModels.from_env()
    assert models.single_shot == "m-single" and models.for_stage("single_shot") == "m-single"

    # The single-shot agent's call: its model, adaptive thinking, the client's max_tokens.
    fake = _client([fake_message(text_block("ok"))])
    llm = LlmClient(fake, models, max_tokens=321)
    calls: list[LlmCall] = []
    await llm.create("single_shot", system="s", messages=[], tools=[], calls=calls)
    kw = fake.beta.messages.create_calls[0]
    assert kw["model"] == "m-single" and kw["max_tokens"] == 321
    assert kw["thinking"] == {"type": "adaptive"}
    assert calls[0].stage == "single_shot" and calls[0].requested_model == "m-single"
