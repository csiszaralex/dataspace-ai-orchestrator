"""Reference scenario: the BME VIK course catalogue (TAD) as a data source for UpskillCorp.

What these tests prove and what they do not: FakeLlm scripts every LLM answer (decompose
schema, search tool calls and picks, policy ranking, compose chain), so the model's judgment
is NOT tested here. What is tested is the wiring around it: the real seed documents
(apps/catalog-stub/seed/seed.json, validator verdicts from seed/expected.json) flow through
the Search stage's RawIndex, the real rules.py, the Policy stage's validator handling and the
Compose stage's allowed-id check. The assertions are about what that non-LLM code decides:
rule results, `excluded`, the validation summary, the ids Compose is offered, and that Compose
makes no model call when no data source is eligible. The model's own behaviour on this scenario
is checked by the e2e test `test_pipeline_on_stub_finds_the_tad_offering` in tests/test_e2e.py.
"""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from orchestrator.models import (
    Candidate,
    CandidateDraft,
    ChainLink,
    ChainProposalDraft,
    ChainSchema,
    GlobalPolicy,
    LayerCandidates,
    LayerRequirement,
    PolicyRanking,
    RankedItem,
    ScoredCandidates,
)
from orchestrator.pipeline import run_pipeline
from orchestrator.rules import evaluate_rules, has_hard_violation
from orchestrator.stages.decompose import DECOMPOSE_SYSTEM
from orchestrator.stages.search import SEARCH_SYSTEM
from tests.fakes import FakeLlm, FakeMcp, fake_message, text_block, tool_use_block

TAD_PROMPT = (
    "Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési "
    "ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi "
    "sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot "
    "az adatforrástól a felhasználóig."
)
TAD_PROMPT_COMMERCIAL = TAD_PROMPT.replace(
    "Nem kereskedelmi, EU-n belüli felhasználás.", "Kereskedelmi felhasználás, EU-n belül."
)

SEED_DIR = Path(__file__).resolve().parents[2] / "catalog-stub" / "seed"
SEED: dict[str, Any] = json.loads((SEED_DIR / "seed.json").read_text(encoding="utf-8"))
EXPECTED: dict[str, Any] = json.loads((SEED_DIR / "expected.json").read_text(encoding="utf-8"))

TAD_OFFERING = "dddddddddddddddddddd0011"   # BME VIK tárgykatalógus
TAD_RESOURCE = "bbbbbbbbbbbbbbbbbbbb0011"   # its edu:CourseDescription sample
TAD_PROVIDER = "aaaaaaaaaaaaaaaaaaaa0013"   # BME VIK
CONSUMER_OFFERING = "dddddddddddddddddddd0023"   # UpskillCorp L&D dashboard
CONSUMER_PARTICIPANT = "aaaaaaaaaaaaaaaaaaaa0010"   # UpskillCorp L&D Kft

TOOLS = [
    {"name": name, "description": "", "input_schema": {"type": "object"}}
    for name in ("search_catalog", "get_service_offering", "validate_offering")
]


def _doc(collection: str, id: str) -> dict[str, Any]:
    return deepcopy(next(d for d in SEED[collection] if d["_id"] == id))


def _populated(id: str) -> dict[str, Any]:
    """The `?populated=true` shape get_service_offering returns (catalog-stub
    Store.populate_offering): providedBy -> participant, dataResources -> resource documents."""
    doc = _doc("serviceofferings", id)
    provider = _doc("participants", doc["providedBy"])
    doc["providedBy"] = provider
    doc["provider"] = provider
    doc["dataResources"] = [_doc("dataresources", r) for r in doc["dataResources"]]
    return doc


def _search_catalog(args: dict[str, Any]) -> str:
    # search hits are the unpopulated seed documents (dataResources as id strings)
    hits = {"data": [TAD_OFFERING], "service": [CONSUMER_OFFERING]}[args["rubric"]]
    return json.dumps({
        "offers": {"total": len(hits), "items": [_doc("serviceofferings", h) for h in hits]},
        "organizations": None, "projects": None, "infrastructureServices": None,
    })


def _validate_offering(args: dict[str, Any]) -> str:
    """Validator verdicts as pinned by the seed's expected.json."""
    if "resourceId" in args:
        verdict = EXPECTED["dataResources"][args["resourceId"]]
        return json.dumps({"overallStatus": verdict["status"], "shaclViolations": [],
                           "feedback": {"summary": verdict["profile"]}})
    verdict = EXPECTED["offerings"][args["offeringId"]]
    return json.dumps({
        "offeringId": args["offeringId"], "overallStatus": verdict["catalogueEntry"],
        "entry": {"overallStatus": verdict["catalogueEntry"], "feedback": {"summary": "entry"}},
        "policies": [{"overallStatus": s} for s in verdict["policies"]],
    })


def _mcp() -> FakeMcp:
    return FakeMcp(TOOLS, {
        "search_catalog": _search_catalog,
        "get_service_offering": lambda a: json.dumps(_populated(a["id"])),
        "validate_offering": _validate_offering,
    })


def _llm(commercial_use: bool, compose_chain: list[ChainLink]) -> FakeLlm:
    llm = FakeLlm()
    llm.create_queue += [
        # data_source layer: search, then fetch the details of the hit
        fake_message(tool_use_block("search_catalog", {"search": "tárgyleírás", "rubric": "data"}),
                     stop_reason="tool_use"),
        fake_message(tool_use_block("get_service_offering", {"id": TAD_OFFERING}),
                     stop_reason="tool_use"),
        fake_message(text_block("found the course catalogue")),
        # consumer layer
        fake_message(tool_use_block("search_catalog", {"search": "dashboard", "rubric": "service"}),
                     stop_reason="tool_use"),
        fake_message(text_block("found the L&D dashboard")),
    ]
    llm.parse_queue += [
        ChainSchema(
            layers=[LayerRequirement(role="data_source", description="BME VIK tárgyleírások",
                                     required_capabilities=["course description", "syllabus"]),
                    LayerRequirement(role="consumer", description="UpskillCorp L&D ajánló",
                                     required_capabilities=["dashboard", "upskilling"])],
            policy=GlobalPolicy(region="EU", commercial_use=commercial_use),
        ),
        LayerCandidates(candidates=[CandidateDraft(id=TAD_OFFERING, name="BME VIK tárgykatalógus",
                                                   summary="tárgyleírások")]),
        LayerCandidates(candidates=[CandidateDraft(id=CONSUMER_OFFERING,
                                                   name="UpskillCorp L&D dashboard",
                                                   summary="belső ajánló")]),
    ]
    if not commercial_use:   # with commercial use every candidate is hard-excluded: no ranking
        llm.parse_queue.append(PolicyRanking(items=[
            RankedItem(candidate_id=TAD_OFFERING, score=0.9, rationale="r"),
            RankedItem(candidate_id=CONSUMER_OFFERING, score=0.8, rationale="r"),
        ]))
    llm.parse_queue.append(ChainProposalDraft(chain=compose_chain, justification="j",
                                              negotiation_plan=[], rejected=[]))
    return llm


CHAIN = [
    ChainLink(layer_role="data_source", candidate_id=TAD_OFFERING,
              name="BME VIK tárgykatalógus", why="w"),
    ChainLink(layer_role="consumer", candidate_id=CONSUMER_OFFERING,
              name="UpskillCorp L&D dashboard", why="w"),
]


def _policy_items(stages: list[Any]) -> dict[str, Any]:
    policy = next(s for s in stages if s.name == "policy")
    return {i.candidate.id: i for i in ScoredCandidates.model_validate(policy.output).items}


def _compose_input(llm: FakeLlm) -> dict[str, Any]:
    call = llm.parse_calls[-1]
    assert call["stage"] == "compose"
    return json.loads(call["messages"][0]["content"])  # type: ignore[no-any-return]


def _tad_candidate() -> Candidate:
    return Candidate(id=TAD_OFFERING, kind="offering", name="BME VIK tárgykatalógus",
                     summary="s", source_tool="search_catalog",
                     raw=_doc("serviceofferings", TAD_OFFERING))


def test_rules_keep_the_tad_offering_for_non_commercial_eu_use() -> None:
    results = evaluate_rules(_tad_candidate(), GlobalPolicy(region="EU", commercial_use=False))
    assert not has_hard_violation(results)
    assert [(r.rule, r.passed, r.detail) for r in results] == [
        ("region", True, "HU in EU"),
        ("commercial_use", True, "no commercial requirement"),
        ("pii", True, "raw PII acceptable"),
    ]


def test_rules_exclude_the_tad_offering_for_commercial_use() -> None:
    results = evaluate_rules(_tad_candidate(), GlobalPolicy(region="EU", commercial_use=True))
    assert any(r.rule == "commercial_use" and not r.passed and r.severity == "hard"
               for r in results)
    assert has_hard_violation(results)
    # the seed's own expectation agrees
    assert TAD_OFFERING in EXPECTED["hardRules"]["commercial_use_excludes"]


async def test_pipeline_puts_the_tad_offering_into_the_chain() -> None:
    llm = _llm(commercial_use=False, compose_chain=CHAIN)
    resp = await run_pipeline(TAD_PROMPT, llm=llm, mcp=_mcp())

    items = _policy_items(resp.trace.stages)
    tad = items[TAD_OFFERING]
    assert tad.excluded is False and tad.layer_role == "data_source"
    assert tad.candidate.source_tool == "get_service_offering"   # full document, not the hit
    assert [(r.rule, r.passed, r.severity) for r in tad.rule_results] == [
        ("region", True, "hard"), ("commercial_use", True, "hard"), ("pii", True, "soft"),
        ("catalogue_entry", True, "soft"),
    ]
    assert tad.validation is not None
    assert tad.validation.overall_status == "VALID" and tad.validation.applicable is True
    assert tad.validation.resource_ids == [TAD_RESOURCE]
    assert items[CONSUMER_OFFERING].excluded is False

    # Compose is offered the ids a negotiation needs (data resource, provider, consumer)
    offered = _compose_input(llm)["candidates_by_layer"]
    assert offered["data_source"][0]["id"] == TAD_OFFERING
    assert offered["data_source"][0]["data_resource_ids"] == [TAD_RESOURCE]
    assert offered["data_source"][0]["provided_by"] == TAD_PROVIDER
    assert offered["consumer"][0]["provided_by"] == CONSUMER_PARTICIPANT

    assert resp.proposal is not None
    source = [link for link in resp.proposal.chain if link.layer_role == "data_source"]
    assert [link.candidate_id for link in source] == [TAD_OFFERING]


async def test_commercial_request_excludes_the_tad_offering_and_ends_without_a_source() -> None:
    """The hard rule excludes the TAD offering, so the data_source layer has no eligible
    candidate: Compose makes no model call and the job ends with an empty chain and the
    exclusions. The scripted compose chain below must stay unused."""
    llm = _llm(commercial_use=True, compose_chain=CHAIN)
    resp = await run_pipeline(TAD_PROMPT_COMMERCIAL, llm=llm, mcp=_mcp(), execute=True)

    items = _policy_items(resp.trace.stages)
    tad = items[TAD_OFFERING]
    assert tad.excluded is True and tad.score == 0.0
    assert tad.rationale == "prohibits commercialize"
    assert ("commercial_use", False, "hard") in [
        (r.rule, r.passed, r.severity) for r in tad.rule_results
    ]
    assert tad.validation is None   # hard-excluded before the data resources are validated
    # the consumer offering carries the same non-commercial policy in the seed
    assert items[CONSUMER_OFFERING].excluded is True

    assert all(c["stage"] != "compose" for c in llm.parse_calls)
    assert resp.proposal is not None
    assert resp.proposal.chain == [] and resp.proposal.negotiation_plan == []
    assert {r.candidate_id: r.reason for r in resp.proposal.rejected} == {
        TAD_OFFERING: "prohibits commercialize",
        CONSUMER_OFFERING: items[CONSUMER_OFFERING].rationale,
    }
    compose = resp.trace.stages[-1]
    assert compose.name == "compose" and compose.status == "ok"
    assert "short-circuited" in compose.input_summary and compose.llm_calls == []
    # nothing to execute, even though the request asked for execution
    assert resp.executed is False and resp.execution == []
    assert [s.name for s in resp.trace.stages] == ["decompose", "search", "policy", "compose"]
    assert "Javasolt lánc" not in resp.reply and "prohibits commercialize" in resp.reply


def test_prompts_name_course_descriptions() -> None:
    assert "course description" in DECOMPOSE_SYSTEM.lower()
    assert "hungarian" in SEARCH_SYSTEM.lower()
