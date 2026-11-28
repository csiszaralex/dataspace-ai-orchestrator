import dataclasses

import pytest
from orchestrator.llm import DEFAULT_MODELS
from orchestrator.mcp_client import ToolError
from orchestrator.testing import FakeMcp

from evalkit.configs import CONFIGS, NoValidatorMcp

OPUS = "claude-opus-5-5"
STAGES = ("decompose", "search", "policy", "compose")


def test_configs_are_k1_to_k4_named_by_their_key() -> None:
    assert list(CONFIGS) == ["K1", "K2", "K3", "K4"]
    assert all(spec.name == name for name, spec in CONFIGS.items())


def test_k1_uses_the_default_stage_models() -> None:
    k1 = CONFIGS["K1"]
    assert k1.mode == "4stage" and k1.validator is True and k1.fork_of is None
    assert {stage: k1.models.for_stage(stage) for stage in STAGES} == DEFAULT_MODELS


def test_k2_is_k1_without_the_validator_forked_from_k1() -> None:
    k1, k2 = CONFIGS["K1"], CONFIGS["K2"]
    assert k2.mode == "4stage" and k2.validator is False and k2.fork_of == "K1"
    assert k2.models == k1.models


def test_k3_is_all_sonnet() -> None:
    k3 = CONFIGS["K3"]
    assert k3.mode == "4stage" and k3.validator is True and k3.fork_of is None
    models = dataclasses.asdict(k3.models)
    assert set(models.values()) == {"claude-sonnet-5-5"}


def test_k4_single_shot_model_is_fable() -> None:
    k4 = CONFIGS["K4"]
    assert k4.mode == "single-shot" and k4.validator is True and k4.fork_of is None
    assert k4.models.single_shot == "claude-fable-5-2"


def test_no_config_lets_opus_write_the_judged_text() -> None:
    for spec in CONFIGS.values():
        assert spec.models.compose != OPUS, spec.name
        assert spec.models.single_shot != OPUS, spec.name


def _tools() -> list[dict[str, object]]:
    return [{"name": n, "description": "", "input_schema": {"type": "object"}}
            for n in ("search_catalog", "validate_offering")]


async def test_no_validator_mcp_fails_only_validate_offering() -> None:
    inner = FakeMcp(_tools(), {"search_catalog": lambda a: "hits",
                               "validate_offering": lambda a: "VALID"})
    mcp = NoValidatorMcp(inner)

    assert await mcp.list_tools() == await inner.list_tools()
    assert await mcp.call_tool("search_catalog", {"search": "x"}) == "hits"
    with pytest.raises(ToolError, match="validator disabled for this configuration"):
        await mcp.call_tool("validate_offering", {"offeringId": "o1"})
    assert inner.calls == [("search_catalog", {"search": "x"})]
