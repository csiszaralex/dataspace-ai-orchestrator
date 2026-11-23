from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from anthropic import APIStatusError
from pydantic import ValidationError

from validator.layers.ai_assessment import AiAssessmentDraft, AiLayer
from validator.models import ShaclViolation


class _Parse:
    def __init__(self, result: Any) -> None:
        self.result, self.calls = result, []

    async def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _client(parse: _Parse) -> Any:
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))


def _msg(draft: AiAssessmentDraft, stop: str = "end_turn") -> Any:
    return SimpleNamespace(parsed_output=draft, stop_reason=stop, model="claude-sonnet-5-5",
                           usage=SimpleNamespace(input_tokens=1, output_tokens=1))


async def test_assess_returns_clamped_assessment_and_sends_context() -> None:
    parse = _Parse(_msg(AiAssessmentDraft(is_semantic_match=False, confidence=1.4,
                                          rationale="időjárás", suggestions=["Nevezd át."])))
    layer = AiLayer(client=_client(parse), model="claude-sonnet-5-5")
    v = [ShaclViolation(path="edu:courseCode", message="m", severity="Violation",
                        constraint="MinCountConstraintComponent")]
    result, err = await layer.assess({"city": "Budapest"}, "edu:CourseGradeRecord",
                                     "Egy hallgató eredménye.", v)
    assert err is None and result is not None
    assert result.is_semantic_match is False and result.confidence == 1.0
    assert result.suggestions == ["Nevezd át."]
    kw = parse.calls[0]
    assert kw["model"] == "claude-sonnet-5-5" and kw["output_format"] is AiAssessmentDraft
    user = kw["messages"][0]["content"]
    assert "Budapest" in user and "Egy hallgató eredménye." in user and "edu:courseCode" in user
    assert "thinking" not in kw and "fallbacks" not in kw


async def test_assess_reports_api_error_without_raising() -> None:
    resp = httpx.Response(529, request=httpx.Request("POST", "https://api.anthropic.com/v1"))
    exc = APIStatusError("overloaded", response=resp, body=None)
    layer = AiLayer(client=_client(_Parse(exc)), model="m")
    result, err = await layer.assess({}, "p", "", [])
    assert result is None and err is not None and "APIStatusError" in err


async def test_assess_reports_validation_error_and_bad_stop_reason() -> None:
    try:
        AiAssessmentDraft(is_semantic_match="nope", confidence=0.1, rationale="", suggestions=[])  # type: ignore[arg-type]
    except ValidationError as exc:
        verr = exc
    layer = AiLayer(client=_client(_Parse(verr)), model="m")
    vresult, verr_text = await layer.assess({}, "p", "", [])
    assert vresult is None and verr_text is not None and "ValidationError" in verr_text
    truncated = _msg(AiAssessmentDraft(is_semantic_match=True, confidence=0.5, rationale="r",
                                       suggestions=[]), stop="max_tokens")
    layer = AiLayer(client=_client(_Parse(truncated)), model="m")
    result, err = await layer.assess({}, "p", "", [])
    assert result is None and err == "stop_reason=max_tokens"


async def test_assess_reports_any_exception_without_raising() -> None:
    exc = TypeError("Could not resolve authentication method")
    layer = AiLayer(client=_client(_Parse(exc)), model="m")
    result, err = await layer.assess({}, "p", "", [])
    assert result is None and err is not None and "TypeError" in err


async def test_assess_handles_missing_parsed_output() -> None:
    msg = SimpleNamespace(parsed_output=None, stop_reason="end_turn")
    layer = AiLayer(client=_client(_Parse(msg)), model="m")
    assert await layer.assess({}, "p", "", []) == (None, "no structured output")


async def test_assess_caps_suggestions_at_five() -> None:
    sugg = [f"s{i}" for i in range(7)]
    draft = AiAssessmentDraft(is_semantic_match=True, confidence=0.5, rationale="r",
                              suggestions=sugg)
    layer = AiLayer(client=_client(_Parse(_msg(draft))), model="m")
    result, err = await layer.assess({}, "p", "", [])
    assert err is None and result is not None and result.suggestions == sugg[:5]


def test_model_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VALIDATOR_AI_MODEL", "claude-x")
    assert AiLayer(client=_client(_Parse(None))).model == "claude-x"
    monkeypatch.delenv("VALIDATOR_AI_MODEL")
    assert AiLayer(client=_client(_Parse(None))).model == "claude-sonnet-5-5"
