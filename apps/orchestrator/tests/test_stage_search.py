import json

import pytest

from orchestrator.mcp_client import ToolError
from orchestrator.models import (
    CandidateDraft,
    ChainSchema,
    GlobalPolicy,
    LayerCandidates,
    LayerRequirement,
    StageRecord,
)
from orchestrator.stages import search as search_mod
from orchestrator.stages.search import RawIndex, run_search
from tests.fakes import FakeLlm, FakeMcp, fake_message, text_block, tool_use_block

TOOLS = [
    {"name": "search_catalog", "description": "", "input_schema": {"type": "object"}},
    {"name": "get_service_offering", "description": "", "input_schema": {"type": "object"}},
    {"name": "validate_offering", "description": "", "input_schema": {"type": "object"}},
    {"name": "register_offering", "description": "", "input_schema": {"type": "object"}},
]

SEARCH_RESULT = json.dumps({
    "offers": {"total": 1, "items": [{"_id": "off1", "name": "Grades FR", "description": "d"}]},
    "organizations": {"total": 1, "items": [{"_id": "org1", "name": "Uni"}]},
    "projects": None,
    "infrastructureServices": {"total": 1, "items": [{"_id": "inf1", "name": "Anonymizer"}]},
})


def _schema() -> ChainSchema:
    return ChainSchema(
        layers=[
            LayerRequirement(
                role="data_source", description="grades", required_capabilities=["grades"]
            ),
            LayerRequirement(role="processing", description="anonymize"),
        ],
        policy=GlobalPolicy(region="EU", pii_handling="anonymized"),
    )


def _record() -> StageRecord:
    return StageRecord(name="search", started_at="2026-09-30T10:00:00Z")


def test_raw_index_classifies_search_and_get_results() -> None:
    idx = RawIndex()
    idx.add_from_tool_result("search_catalog", SEARCH_RESULT)
    idx.add_from_tool_result(
        "get_service_offering",
        json.dumps({"_id": "off1", "name": "Grades FR", "location": "FR"}),
    )
    idx.add_from_tool_result("list_global_purposes", json.dumps([{"_id": "p1"}]))  # ignored kind
    idx.add_from_tool_result("search_catalog", "not json")  # ignored
    assert idx.get("off1") == (
        "offering", {"_id": "off1", "name": "Grades FR", "location": "FR"}
    )  # get_* overrides
    assert idx.get("org1")[0] == "participant"  # type: ignore[index]
    assert idx.get("inf1")[0] == "infrastructure"  # type: ignore[index]
    assert idx.get("p1") is None
    assert {c["id"] for c in idx.compact()} == {"off1", "org1", "inf1"}


def test_raw_index_ignores_non_list_items() -> None:
    idx = RawIndex()
    idx.add_from_tool_result(
        "search_catalog", json.dumps({"offers": {"items": None}, "organizations": {"items": 5}})
    )
    idx.add_from_tool_result("list_participant_offerings", json.dumps({"items": None}))
    assert idx.compact() == []


async def test_search_runs_loop_per_layer_and_builds_pool() -> None:
    llm = FakeLlm()
    # layer 1: one tool turn, then end_turn; layer 2: end_turn immediately
    llm.create_queue += [
        fake_message(
            tool_use_block("search_catalog", {"search": "grades"}), stop_reason="tool_use"
        ),
        fake_message(text_block("Found Grades FR."), stop_reason="end_turn"),
        fake_message(text_block("Nothing more."), stop_reason="end_turn"),
    ]
    llm.parse_queue += [
        LayerCandidates(candidates=[CandidateDraft(id="off1", name="Grades FR", summary="fits"),
                                    CandidateDraft(id="ghost", name="Hallucinated", summary="?")]),
        LayerCandidates(candidates=[CandidateDraft(id="inf1", name="Anonymizer", summary="anon")]),
    ]
    mcp = FakeMcp(TOOLS, {"search_catalog": lambda a: SEARCH_RESULT})
    record = _record()
    pool = await run_search(_schema(), llm, mcp, record)

    assert list(pool.by_layer) == ["data_source", "processing"]
    ds = pool.by_layer["data_source"]
    assert [c.id for c in ds] == ["off1"]              # ghost dropped
    assert (
        ds[0].kind == "offering"
        and ds[0].raw["name"] == "Grades FR"
        and ds[0].source_tool == "search_catalog"
    )
    assert pool.by_layer["processing"][0].kind == "infrastructure"
    assert mcp.calls == [("search_catalog", {"search": "grades"})]
    assert (
        [t.name for t in record.tool_calls] == ["search_catalog"]
        and record.tool_calls[0].is_error is False
    )
    # validate_offering (policy tool) and register_offering (write tool) are not offered
    # to the Search model: only the read allowlist passes through
    offered = {t["name"] for t in llm.create_calls[0]["tools"]}
    assert "validate_offering" not in offered and "register_offering" not in offered
    # the tool result went back to the model as a tool_result block
    second = llm.create_calls[1]["messages"]
    assert second[-1]["role"] == "user" and second[-1]["content"][0]["tool_use_id"] == "tu_1"
    # the final parse got the compact index, not the tool history
    assert len(llm.parse_calls[0]["messages"]) == 1
    parse_msg = llm.parse_calls[0]["messages"][0]["content"]
    assert "off1" in parse_msg and "Found Grades FR." in parse_msg
    assert len(record.llm_calls) == 5


async def test_search_records_tool_error_and_continues() -> None:
    llm = FakeLlm()
    llm.create_queue += [
        fake_message(tool_use_block("get_service_offering", {"id": "x"}), stop_reason="tool_use"),
        fake_message(text_block("done"), stop_reason="end_turn"),
    ]
    llm.parse_queue += [LayerCandidates(candidates=[])]
    mcp = FakeMcp(TOOLS, {"get_service_offering": lambda a: ToolError("Catalog API 404")})
    schema = ChainSchema(layers=[LayerRequirement(role="data_source", description="d")])
    record = _record()
    pool = await run_search(schema, llm, mcp, record)
    assert pool.by_layer == {"data_source": []}
    assert record.tool_calls[0].is_error is True and "404" in record.tool_calls[0].result_preview
    tool_result = llm.create_calls[1]["messages"][-1]["content"][0]
    assert tool_result["is_error"] is True


@pytest.mark.parametrize("tool", ["request_data_exchange", "register_offering"])
async def test_search_refuses_a_tool_it_did_not_offer(tool: str) -> None:
    llm = FakeLlm()
    llm.create_queue += [
        fake_message(tool_use_block(tool, {"negotiationId": "n1"}), stop_reason="tool_use"),
        fake_message(text_block("done"), stop_reason="end_turn"),
    ]
    llm.parse_queue += [LayerCandidates(candidates=[])]
    mcp = FakeMcp(TOOLS, {})
    mcp.add_tool("request_data_exchange", lambda a: json.dumps({"dataExchangeId": "dx1"}))
    schema = ChainSchema(layers=[LayerRequirement(role="data_source", description="d")])
    record = _record()
    await run_search(schema, llm, mcp, record)
    assert mcp.calls == []
    assert tool not in [t["name"] for t in llm.create_calls[0]["tools"]]
    assert record.tool_calls[0].name == tool and record.tool_calls[0].is_error is True
    tool_result = llm.create_calls[1]["messages"][-1]["content"][0]
    assert tool_result == {"type": "tool_result", "tool_use_id": "tu_1", "is_error": True,
                           "content": f"[error] tool {tool} is not available"}


async def test_search_stops_at_max_turns_and_on_max_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_mod, "MAX_TURNS", 2)
    llm = FakeLlm()
    llm.create_queue += [
        fake_message(tool_use_block("search_catalog", {"search": "a"}), stop_reason="tool_use"),
        fake_message(
            tool_use_block("search_catalog", {"search": "b"}, id="tu_2"), stop_reason="tool_use"
        ),
        fake_message(text_block("cut"), stop_reason="max_tokens"),   # layer 2: stops immediately
    ]
    llm.parse_queue += [LayerCandidates(candidates=[]), LayerCandidates(candidates=[])]
    mcp = FakeMcp(TOOLS, {"search_catalog": lambda a: SEARCH_RESULT})
    schema = ChainSchema(layers=[LayerRequirement(role="data_source", description="d"),
                                 LayerRequirement(role="consumer", description="c")])
    await run_search(schema, llm, mcp, _record())
    assert len(mcp.calls) == 2           # MAX_TURNS=2 -> two tool turns, then parse
    assert len(llm.create_calls) == 3    # 2 (layer 1) + 1 (layer 2, max_tokens)
