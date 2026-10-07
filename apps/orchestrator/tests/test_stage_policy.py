import json

import pytest

from orchestrator.mcp_client import ToolError
from orchestrator.models import (
    Candidate,
    CandidatePool,
    GlobalPolicy,
    PolicyRanking,
    RankedItem,
    StageRecord,
)
from orchestrator.stages import policy as policy_mod
from orchestrator.stages.policy import UNAVAILABLE, run_policy
from tests.fakes import FakeLlm, FakeMcp

TOOLS = [{"name": "validate_offering", "description": "", "input_schema": {"type": "object"}}]


def _cand(id: str, kind: str = "offering", **raw: object) -> Candidate:
    return Candidate(id=id, kind=kind, name=id.upper(), summary="s", source_tool="t", raw=dict(raw))  # type: ignore[arg-type]


def _pool() -> CandidatePool:
    return CandidatePool(by_layer={
        "data_source": [_cand("fr", location="FR"), _cand("us", location="US")],
        "processing": [_cand("anon", kind="infrastructure")],
    })


def _record() -> StageRecord:
    return StageRecord(name="policy", started_at="2026-09-30T10:00:00Z")


def _valid(_: dict[str, object]) -> str:
    return json.dumps({"overallStatus": "VALID", "shaclViolations": []})


async def test_policy_excludes_hard_violations_validates_sources_and_ranks_rest() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[
        RankedItem(candidate_id="fr", score=0.9, rationale="EU, valid"),
        RankedItem(candidate_id="anon", score=1.7, rationale="clamped"),
    ]))
    mcp = FakeMcp(TOOLS, {"validate_offering": _valid})
    record = _record()
    scored = await run_policy(_pool(), GlobalPolicy(region="EU"), llm, mcp, record)

    by_id = {s.candidate.id: s for s in scored.items}
    assert (
        by_id["us"].excluded is True and by_id["us"].score == 0.0
        and "US not in EU" in by_id["us"].rationale
    )
    assert (
        by_id["fr"].excluded is False and by_id["fr"].score == 0.9
        and by_id["fr"].layer_role == "data_source"
    )
    assert by_id["anon"].score == 1.0                       # clamped
    # validator called for data_source offerings only (also for the excluded one? no: skipped)
    assert mcp.calls == [("validate_offering", {"offeringId": "fr"})]
    assert by_id["fr"].validation is not None and by_id["fr"].validation.overall_status == "VALID"
    assert by_id["fr"].validation.applicable is False       # proxy verdict (contract note 3)
    assert by_id["anon"].validation is None
    assert [t.name for t in record.tool_calls] == ["validate_offering"]
    # LLM saw only the non-excluded candidates
    sent = llm.parse_calls[0]["messages"][0]["content"]
    assert '"fr"' in sent and '"anon"' in sent and '"us"' not in sent


async def test_policy_validator_unavailable_is_not_exclusion() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="fr", score=0.6, rationale="r")])
    )
    mcp = FakeMcp(TOOLS, {"validate_offering": lambda a: ToolError("validator unavailable")})
    pool = CandidatePool(by_layer={"data_source": [_cand("fr")]})
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    item = scored.items[0]
    assert item.excluded is False and item.validation is not None
    assert item.validation.overall_status == UNAVAILABLE and item.validation.applicable is False
    assert record.tool_calls[0].is_error is True


async def test_policy_invalid_excludes_only_when_applicable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invalid = lambda a: json.dumps({  # noqa: E731
        "overallStatus": "INVALID_MISSING_REQUIRED",
        "shaclViolations": [
            {"path": "edu:courseCode", "message": "m", "severity": "Violation"}
        ],
    })
    pool = CandidatePool(by_layer={"data_source": [_cand("x")]})

    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="x", score=0.4, rationale="warn")])
    )
    scored = await run_policy(
        pool, GlobalPolicy(), llm, FakeMcp(TOOLS, {"validate_offering": invalid}), _record()
    )
    assert scored.items[0].excluded is False  # proxy -> not applicable -> not excluded
    assert scored.items[0].validation.feedback_summary == "1 SHACL violations"  # type: ignore[union-attr]

    monkeypatch.setattr(policy_mod, "PROXY_VALIDATION", False)  # the later behaviour
    llm2 = FakeLlm()                                            # no ranking call expected
    scored = await run_policy(
        pool, GlobalPolicy(), llm2, FakeMcp(TOOLS, {"validate_offering": invalid}), _record()
    )
    assert scored.items[0].excluded is True and scored.items[0].validation.applicable is True  # type: ignore[union-attr]
    assert "INVALID_MISSING_REQUIRED" in scored.items[0].rationale
    assert llm2.parse_calls == []


async def test_policy_unranked_candidate_gets_default_score() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[]))
    pool = CandidatePool(by_layer={"processing": [_cand("anon", kind="infrastructure")]})
    scored = await run_policy(pool, GlobalPolicy(), llm, FakeMcp(TOOLS, {}), _record())
    assert scored.items[0].score == 0.5 and scored.items[0].rationale == "not ranked by model"


async def test_policy_empty_pool_makes_no_calls() -> None:
    llm = FakeLlm()
    scored = await run_policy(CandidatePool(), GlobalPolicy(), llm, FakeMcp(TOOLS, {}), _record())
    assert scored.items == [] and llm.parse_calls == []
