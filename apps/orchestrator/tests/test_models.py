"""Model-level invariants: defaults, bounds, JSON round-trip."""

import pytest
from pydantic import ValidationError

from orchestrator.models import (
    Candidate,
    CandidatePool,
    ChainLink,
    ChainProposal,
    ChainSchema,
    GlobalPolicy,
    LayerRequirement,
    LlmCall,
    PipelineResponse,
    RuleResult,
    ScoredCandidate,
    ScoredCandidates,
    StageRecord,
    StageTrace,
    ToolCall,
    ValidationSummary,
)


def test_chain_schema_defaults_and_roundtrip() -> None:
    schema = ChainSchema(
        layers=[
            LayerRequirement(
                role="data_source",
                description="edu grades",
                required_capabilities=["grades"],
            ),
            LayerRequirement(role="consumer", description="model training"),
        ],
        policy=GlobalPolicy(region="EU", commercial_use=False),
    )
    assert schema.policy.pii_handling is None
    assert schema.policy.other == []
    assert schema.layers[1].required_capabilities == []
    again = ChainSchema.model_validate_json(schema.model_dump_json())
    assert again == schema


def test_layer_role_is_restricted() -> None:
    with pytest.raises(ValidationError):
        LayerRequirement(role="broker", description="x")  # type: ignore[arg-type]


def test_scored_candidate_score_bounds() -> None:
    cand = Candidate(id="c1", kind="offering", name="X", summary="s", source_tool="search_catalog")
    ok = ScoredCandidate(candidate=cand, layer_role="data_source", score=0.5, rationale="r")
    assert ok.excluded is False and ok.rule_results == [] and ok.validation is None
    with pytest.raises(ValidationError):
        ScoredCandidate(candidate=cand, layer_role="data_source", score=1.5, rationale="r")


def test_rule_result_severity_default_is_hard() -> None:
    r = RuleResult(rule="region", passed=False, detail="FR != EU")
    assert r.severity == "hard"


def test_validation_summary_applicable_default_false() -> None:
    v = ValidationSummary(overall_status="VALID", feedback_summary="ok")
    assert v.applicable is False


def test_stage_trace_serializes_nested_records() -> None:
    rec = StageRecord(
        name="search",
        status="ok",
        started_at="2026-09-30T10:00:00Z",
        duration_ms=12,
    )
    rec.llm_calls.append(
        LlmCall(
            stage="search",
            requested_model="m",
            model="m",
            input_tokens=1,
            output_tokens=2,
            duration_ms=3,
            fallback_used=False,
            stop_reason="end_turn",
        )
    )
    rec.tool_calls.append(
        ToolCall(
            name="search_catalog",
            arguments={"search": "x"},
            result_preview="{}",
            duration_ms=4,
            is_error=False,
        )
    )
    trace = StageTrace(stages=[rec])
    data = trace.model_dump()
    assert data["stages"][0]["tool_calls"][0]["name"] == "search_catalog"
    assert data["stages"][0]["llm_calls"][0]["fallback_used"] is False


def test_pipeline_response_shape() -> None:
    proposal = ChainProposal(
        chain=[
            ChainLink(
                layer_role="data_source", candidate_id="c1", name="X", why="w"
            )
        ],
        justification="j",
    )
    resp = PipelineResponse(
        proposal=proposal,
        trace=StageTrace(),
        mode="4stage",
        executed=False,
        reply="text",
    )
    assert (
        resp.proposal is not None
        and resp.proposal.negotiation_plan == []
        and resp.proposal.rejected == []
    )
    assert resp.model_dump()["mode"] == "4stage"


def test_candidate_pool_by_layer_defaults_empty() -> None:
    assert CandidatePool().by_layer == {}
    assert ScoredCandidates().items == []
