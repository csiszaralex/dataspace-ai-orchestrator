import json

from orchestrator.mcp_client import ToolError
from orchestrator.models import (
    Candidate,
    CandidatePool,
    GlobalPolicy,
    PolicyRanking,
    RankedItem,
    StageRecord,
)
from orchestrator.stages.policy import NO_RESOURCES, UNAVAILABLE, run_policy
from tests.fakes import FakeLlm, FakeMcp

TOOLS = [{"name": "validate_offering", "description": "", "input_schema": {"type": "object"}},
         {"name": "get_service_offering", "description": "", "input_schema": {"type": "object"}}]


def _cand(id: str, kind: str = "offering", **raw: object) -> Candidate:
    return Candidate(id=id, kind=kind, name=id.upper(), summary="s", source_tool="t", raw=dict(raw))  # type: ignore[arg-type]


def _record() -> StageRecord:
    return StageRecord(name="policy", started_at="2026-10-08T10:00:00Z")


def _result(status: str, violations: int = 0, summary: str = "ok") -> str:
    return json.dumps({
        "overallStatus": status,
        "shaclViolations": [
            {"path": "edu:x", "message": "m", "severity": "Violation"}
        ] * violations,
        "feedback": {"summary": summary, "items": [], "aiSuggestions": []},
    })


def _validator(by_id: dict[str, str]):  # type: ignore[no-untyped-def]
    return lambda a: by_id[a["resourceId"]] if "resourceId" in a else _entry("VALID")


async def test_policy_validates_each_data_resource_and_ranks_rest() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[
        RankedItem(candidate_id="fr", score=0.9, rationale="EU, valid"),
        RankedItem(candidate_id="anon", score=1.7, rationale="clamped"),
    ]))
    mcp = FakeMcp(TOOLS, {"validate_offering": _validator({"dr1": _result("VALID")})})
    pool = CandidatePool(by_layer={
        "data_source": [_cand("fr", location="FR", dataResources=[{"_id": "dr1", "name": "x"}]),
                        _cand("us", location="US", dataResources=["dr9"])],
        "processing": [_cand("anon", kind="infrastructure")],
    })
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(region="EU"), llm, mcp, record)

    by_id = {s.candidate.id: s for s in scored.items}
    assert by_id["us"].excluded is True and "US not in EU" in by_id["us"].rationale
    assert by_id["fr"].excluded is False and by_id["fr"].score == 0.9
    assert by_id["anon"].score == 1.0
    # us: hard-excluded, skipped
    assert mcp.calls == [
        ("validate_offering", {"offeringId": "fr"}),
        ("validate_offering", {"resourceId": "dr1"}),
        ("validate_offering", {"offeringId": "us"}),
    ]
    v = by_id["fr"].validation
    assert v is not None and v.overall_status == "VALID" and v.applicable is True
    assert v.resource_ids == ["dr1"] and v.feedback_summary == "dr1: ok"
    assert by_id["anon"].validation is None
    sent = llm.parse_calls[0]["messages"][0]["content"]
    assert '"fr"' in sent and '"us"' not in sent


async def test_policy_hydrates_compact_offering_via_get_service_offering() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="c", score=0.5, rationale="r")])
    )
    mcp = FakeMcp(TOOLS, {
        "get_service_offering": lambda a: json.dumps({"_id": "c", "location": "HU",
                                                      "dataResources": [{"_id": "dr1"}, "dr2"]}),
        "validate_offering": _validator({"dr1": _result("VALID"), "dr2": _result("NO_SAMPLE")}),
    })
    # from search_catalog: no dataResources
    pool = CandidatePool(by_layer={"data_source": [_cand("c")]})
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    assert mcp.calls == [
        ("get_service_offering", {"id": "c"}),
        ("validate_offering", {"offeringId": "c"}),
        ("validate_offering", {"resourceId": "dr1"}),
        ("validate_offering", {"resourceId": "dr2"}),
    ]
    v = scored.items[0].validation
    assert v is not None and v.resource_ids == ["dr1", "dr2"]
    assert v.overall_status == "VALID" and v.applicable is True   # worst applicable wins
    assert scored.items[0].candidate.raw["location"] == "HU"       # hydrated raw kept for Compose
    assert [t.name for t in record.tool_calls] == ["get_service_offering", "validate_offering",
                                                   "validate_offering", "validate_offering"]


async def test_policy_hydration_failure_is_unavailable_not_no_resources() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="c", score=0.5, rationale="r")])
    )
    mcp = FakeMcp(TOOLS, {"get_service_offering": lambda a: ToolError("Catalog API 404"),
                          "validate_offering": _validator({})})
    record = _record()
    pool = CandidatePool(by_layer={"data_source": [_cand("c")]})
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    item = scored.items[0]
    assert item.validation is not None
    assert item.validation.overall_status == UNAVAILABLE and item.validation.applicable is False
    assert "hydration failed" in item.validation.feedback_summary
    assert [c[0] for c in mcp.calls] == ["get_service_offering", "validate_offering"]
    assert mcp.calls[1] == ("validate_offering", {"offeringId": "c"})
    assert record.tool_calls[0].is_error is True
    assert item.excluded is False


async def test_policy_invalid_excludes_warning_does_not_and_worst_applicable_wins() -> None:
    mcp = FakeMcp(TOOLS, {"validate_offering": _validator({
        "a": _result("VALID_WITH_WARNING", summary="warn"),
        "b": _result("INVALID_MISSING_REQUIRED", 1, summary="missing"),
        "w": _result("VALID_WITH_WARNING", summary="warn"),
    })})
    pool = CandidatePool(by_layer={"data_source": [
        _cand("bad", dataResources=["a", "b"]), _cand("warn", dataResources=["w"]),
    ]})
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="warn", score=0.6, rationale="r")])
    )
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, _record())
    by_id = {s.candidate.id: s for s in scored.items}
    assert by_id["bad"].excluded is True and by_id["bad"].score == 0.0
    assert "INVALID_MISSING_REQUIRED" in by_id["bad"].rationale
    assert by_id["bad"].validation is not None
    assert by_id["bad"].validation.overall_status == "INVALID_MISSING_REQUIRED"
    assert by_id["bad"].validation.feedback_summary == "a: warn; b: missing"
    assert by_id["warn"].excluded is False and by_id["warn"].score == 0.6
    sent = llm.parse_calls[0]["messages"][0]["content"]
    assert '"warn"' in sent and '"bad"' not in sent


async def test_policy_not_applicable_statuses_never_exclude() -> None:
    mcp = FakeMcp(TOOLS, {"validate_offering": lambda a: {
        "ns": _result("NO_SAMPLE"), "dn": ToolError("validator unavailable"),
        "nf": json.dumps({"error": "resource-not-found"}),
    }[a["resourceId"]] if "resourceId" in a else _entry("VALID")})
    pool = CandidatePool(by_layer={"data_source": [
        _cand("s", dataResources=["ns"]), _cand("d", dataResources=["dn"]),
        _cand("n", dataResources=["nf"]), _cand("e", dataResources=[]),
    ]})
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[]))
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    by_id = {s.candidate.id: s for s in scored.items}
    assert all(s.excluded is False for s in scored.items)
    assert by_id["s"].validation.overall_status == "NO_SAMPLE"      # type: ignore[union-attr]
    assert by_id["d"].validation.overall_status == UNAVAILABLE      # type: ignore[union-attr]
    assert by_id["n"].validation.overall_status == UNAVAILABLE      # type: ignore[union-attr]
    assert by_id["e"].validation.overall_status == NO_RESOURCES     # type: ignore[union-attr]
    assert all(s.validation.applicable is False for s in scored.items)  # type: ignore[union-attr]
    errors = [t for t in record.tool_calls if t.is_error]
    assert len(errors) == 2 and mcp.calls[-2] == ("validate_offering", {"resourceId": "nf"})
    assert '"s"' in llm.parse_calls[0]["messages"][0]["content"]


async def test_policy_unparseable_validator_payloads_are_unavailable() -> None:
    mcp = FakeMcp(TOOLS, {"validate_offering": lambda a: {
        "l": "[1, 2]", "t": '{"overallStatus": 5, "feedback": "x"}', "j": "not json",
    }[a["resourceId"]] if "resourceId" in a else _entry("VALID")})
    pool = CandidatePool(by_layer={"data_source": [_cand("c", dataResources=["l", "t", "j"])]})
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[]))
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    v = scored.items[0].validation
    assert v is not None and v.overall_status == UNAVAILABLE and v.applicable is False
    resource_calls = [t for t in record.tool_calls if "resourceId" in t.arguments]
    assert len(resource_calls) == 3 and all(t.is_error for t in resource_calls)


async def test_policy_caps_resources_per_offering_at_three() -> None:
    mcp = FakeMcp(TOOLS, {"validate_offering": lambda a: _result("VALID")})
    pool = CandidatePool(by_layer={"data_source": [_cand("c", dataResources=["1", "2", "3", "4"])]})
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[]))
    await run_policy(pool, GlobalPolicy(), llm, mcp, _record())
    assert [c[1]["resourceId"] for c in mcp.calls if "resourceId" in c[1]] == ["1", "2", "3"]


async def test_policy_empty_pool_makes_no_calls() -> None:
    llm = FakeLlm()
    scored = await run_policy(CandidatePool(), GlobalPolicy(), llm, FakeMcp(TOOLS, {}), _record())
    assert scored.items == [] and llm.parse_calls == []


async def test_policy_semantic_mismatch_is_informational() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="c", score=0.5, rationale="r")])
    )
    mcp = FakeMcp(TOOLS, {
        "validate_offering": _validator({"x": _result("INVALID_SEMANTIC_MISMATCH", 4,
                                                      summary="no profile")}),
    })
    pool = CandidatePool(by_layer={"data_source": [_cand("c", dataResources=["x"])]})
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, _record())

    item = scored.items[0]
    assert item.excluded is False
    assert item.validation is not None
    assert item.validation.applicable is False
    assert item.validation.overall_status == "INVALID_SEMANTIC_MISMATCH"
    assert len(llm.parse_calls) == 1
    assert '"c"' in llm.parse_calls[0]["messages"][0]["content"]


async def test_policy_hydrated_fields_feed_rules() -> None:
    llm = FakeLlm()
    mcp = FakeMcp(TOOLS, {
        "get_service_offering": lambda a: json.dumps(
            {"_id": "c", "location": "US", "dataResources": ["dr1"]}),
        "validate_offering": _validator({}),
    })
    pool = CandidatePool(by_layer={"data_source": [_cand("c")]})
    scored = await run_policy(pool, GlobalPolicy(region="EU"), llm, mcp, _record())

    item = scored.items[0]
    assert item.excluded is True and "US not in EU" in item.rationale
    assert mcp.calls == [("get_service_offering", {"id": "c"}),
                         ("validate_offering", {"offeringId": "c"})]
    assert llm.parse_calls == []


def _entry(status: str, summary: str = "entry ok", policies: list[str] | None = None) -> str:
    return json.dumps({
        "offeringId": "x", "overallStatus": status,
        "entry": {"overallStatus": status, "feedback": {"summary": summary}},
        "policies": [{"overallStatus": p} for p in (policies or [])],
    })


def _dual(by_resource: dict[str, str], by_offering: dict[str, str]):  # type: ignore[no-untyped-def]
    """validate_offering handler for both resourceId and offeringId calls."""
    def handler(a: dict[str, object]) -> str:
        if "resourceId" in a:
            return by_resource[str(a["resourceId"])]
        return by_offering[str(a["offeringId"])]
    return handler


async def test_policy_adds_catalogue_entry_soft_rule_from_offering_validation() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(PolicyRanking(items=[
        RankedItem(candidate_id="ok", score=0.9, rationale="r"),
        RankedItem(candidate_id="weak", score=0.4, rationale="r"),
    ]))
    mcp = FakeMcp(TOOLS, {"validate_offering": _dual(
        {"dr1": _result("VALID"), "dr2": _result("VALID")},
        {"ok": _entry("VALID"), "weak": _entry("INVALID_MISSING_REQUIRED", "Hiányzik a policy",
                                               ["INVALID_MISSING_REQUIRED"])},
    )})
    pool = CandidatePool(by_layer={"data_source": [
        _cand("ok", dataResources=[{"_id": "dr1"}]),
        _cand("weak", dataResources=[{"_id": "dr2"}]),
    ]})
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, _record())
    by_id = {s.candidate.id: s for s in scored.items}
    ok_rule = next(r for r in by_id["ok"].rule_results if r.rule == "catalogue_entry")
    weak_rule = next(r for r in by_id["weak"].rule_results if r.rule == "catalogue_entry")
    assert ok_rule.passed is True and ok_rule.severity == "soft"
    assert ok_rule.detail.startswith("VALID")
    assert weak_rule.passed is False and "Hiányzik a policy" in weak_rule.detail
    assert by_id["weak"].excluded is False            # soft: never excludes
    assert mcp.calls.count(("validate_offering", {"offeringId": "ok"})) == 1
    sent = llm.parse_calls[0]["messages"][0]["content"]
    assert "catalogue_entry" in sent


async def test_catalogue_entry_rule_is_neutral_when_validator_unavailable() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="c", score=0.5, rationale="r")])
    )

    def handler(a: dict[str, object]) -> object:
        if "offeringId" in a:
            return ToolError("validator down")
        return _result("VALID")

    mcp = FakeMcp(TOOLS, {"validate_offering": handler})
    pool = CandidatePool(by_layer={"data_source": [_cand("c", dataResources=[{"_id": "dr1"}])]})
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    rule = next(r for r in scored.items[0].rule_results if r.rule == "catalogue_entry")
    assert rule.passed is True and rule.detail == "no data (validator unavailable)"
    assert any(t.name == "validate_offering" and t.is_error for t in record.tool_calls)


async def test_policy_call_swallows_non_tool_exceptions_as_unavailable() -> None:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="c", score=0.5, rationale="r")])
    )

    def boom(a: dict[str, object]) -> object:
        if "offeringId" in a:
            return _entry("VALID")
        return RuntimeError("transport reset")

    mcp = FakeMcp(TOOLS, {"validate_offering": boom})
    pool = CandidatePool(by_layer={"data_source": [_cand("c", dataResources=[{"_id": "dr1"}])]})
    record = _record()
    scored = await run_policy(pool, GlobalPolicy(), llm, mcp, record)
    v = scored.items[0].validation
    assert v is not None and v.overall_status == UNAVAILABLE and v.applicable is False
    assert "RuntimeError: transport reset" in v.feedback_summary
    assert record.tool_calls[-1].is_error is True


def _catalogue_rule(scored: object):  # type: ignore[no-untyped-def]
    return next(r for r in scored.items[0].rule_results  # type: ignore[attr-defined]
                if r.rule == "catalogue_entry")


async def _run_single(offering_reply: str) -> tuple[object, StageRecord]:
    llm = FakeLlm()
    llm.parse_queue.append(
        PolicyRanking(items=[RankedItem(candidate_id="c", score=0.5, rationale="r")])
    )
    mcp = FakeMcp(TOOLS, {"validate_offering": _dual({"dr1": _result("VALID")},
                                                     {"c": offering_reply})})
    pool = CandidatePool(by_layer={"data_source": [_cand("c", dataResources=[{"_id": "dr1"}])]})
    record = _record()
    return await run_policy(pool, GlobalPolicy(), llm, mcp, record), record


async def test_catalogue_entry_unparseable_payload_is_neutral_and_flagged() -> None:
    for reply in ("not json", json.dumps({"overallStatus": 5})):
        scored, record = await _run_single(reply)
        rule = _catalogue_rule(scored)
        assert rule.passed is True and rule.detail.startswith("no data (unparseable")
        offering_call = next(t for t in record.tool_calls if "offeringId" in t.arguments)
        assert offering_call.is_error is True


async def test_catalogue_entry_detail_lists_policy_statuses() -> None:
    scored, _ = await _run_single(
        _entry("INVALID_MISSING_REQUIRED", "missing", ["VALID", "INVALID_MISSING_REQUIRED"])
    )
    rule = _catalogue_rule(scored)
    assert rule.passed is False
    assert rule.detail == (
        "INVALID_MISSING_REQUIRED: missing; policies: ['VALID', 'INVALID_MISSING_REQUIRED']"
    )


async def test_catalogue_entry_valid_with_warning_passes() -> None:
    scored, _ = await _run_single(_entry("VALID_WITH_WARNING", "warn"))
    rule = _catalogue_rule(scored)
    assert rule.passed is True and rule.detail == "VALID_WITH_WARNING: warn"
