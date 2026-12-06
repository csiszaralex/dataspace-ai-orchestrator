import json
from typing import Any

import pytest
from orchestrator.models import (
    Candidate,
    CandidateKind,
    CandidatePool,
    ChainLink,
    ChainProposal,
    ChainSchema,
    GlobalPolicy,
    LayerRequirement,
    PlannedWrite,
    ScoredCandidate,
    ScoredCandidates,
    StageTrace,
)
from orchestrator.pipeline import StagedOutput

from evalkit.checks import (
    CHECK_KEYS,
    check_reply_ids,
    check_staged,
    exclusion_outcomes,
    failed_run_checks,
    passed,
)
from evalkit.record_sources import CATALOG_SEED_FILE
from evalkit.scenarios import SCENARIOS_DIR, Scenario, load_scenarios
from evalkit.seed_index import SeedIndex

SEED = SeedIndex.from_file()
SEED_DOC: dict[str, Any] = json.loads(CATALOG_SEED_FILE.read_text(encoding="utf-8"))
DOCS: dict[str, dict[str, Any]] = {d["_id"]: d for docs in SEED_DOC.values()
                                   if isinstance(docs, list) for d in docs}
SCENARIOS = load_scenarios(SCENARIOS_DIR, SEED)
CANDIDATE_KINDS: dict[str | None, CandidateKind] = {
    "serviceoffering": "offering", "infrastructureservice": "infrastructure",
    "participant": "participant",
}


def _candidate(id: str) -> Candidate:
    return Candidate(id=id, kind=CANDIDATE_KINDS[SEED.kind_of(id)], name=SEED.name_of(id) or id,
                     summary="s", source_tool="search_catalog", raw=DOCS[id])


def _plan(chain: list[ChainLink]) -> list[PlannedWrite]:
    by_role = {link.layer_role: link.candidate_id for link in chain}
    source, consumer = by_role.get("data_source"), by_role.get("consumer")
    if source is None:
        return []
    plan = [PlannedWrite(tool="register_offering",
                         arguments={"name": "n", "description": "d",
                                    "basedOnOfferingId": source}),
            PlannedWrite(tool="patch_quality_score",
                         arguments={"resourceId": DOCS[source]["dataResources"][0],
                                    "score": "0.9"})]
    if consumer is not None:
        plan.append(PlannedWrite(tool="start_negotiation", arguments={
            "offeringId": source, "consumerId": DOCS[consumer]["providedBy"],
            "consumerOfferingId": consumer, "purpose": "research"}))
    return plan


def oracle_output(scenario: Scenario, seed: SeedIndex) -> tuple[StagedOutput, CandidatePool]:
    """The right answer, made from the scenario's own expectation."""
    expect = scenario.expect
    schema = ChainSchema(
        layers=[LayerRequirement(role=role, description="d") for role in expect.layers],
        policy=GlobalPolicy.model_validate(expect.policy),
    )
    pool = CandidatePool()
    items: list[ScoredCandidate] = []
    for role, ids in expect.must_include_any.items():
        pool.by_layer[role] = [_candidate(i) for i in ids]
        items += [ScoredCandidate(candidate=_candidate(i), layer_role=role, score=0.9,
                                  rationale="r") for i in ids]
    first_role = expect.layers[0]
    for i in expect.must_exclude:
        assert seed.kind_of(i) is not None
        pool.by_layer.setdefault(first_role, []).append(_candidate(i))
        items.append(ScoredCandidate(candidate=_candidate(i), layer_role=first_role,
                                     excluded=True, score=0.0, rationale="excluded"))
    chain = [ChainLink(layer_role=role, candidate_id=ids[0], name=seed.name_of(ids[0]) or "",
                       why="w")
             for role, ids in expect.must_include_any.items()]
    proposal = ChainProposal(chain=chain, justification="j", negotiation_plan=_plan(chain))
    out = StagedOutput(schema=schema, scored=ScoredCandidates(items=items), proposal=proposal,
                       trace=StageTrace())
    return out, pool


def _with_chain(out: StagedOutput, chain: list[ChainLink],
                plan: list[PlannedWrite] | None = None) -> StagedOutput:
    proposal = out.proposal.model_copy(update={
        "chain": chain, "negotiation_plan": plan if plan is not None else []})
    return StagedOutput(schema=out.schema, scored=out.scored, proposal=proposal, trace=out.trace)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.id for s in SCENARIOS])
def test_oracle_passes_every_check(scenario: Scenario) -> None:
    out, pool = oracle_output(scenario, SEED)
    checks = check_staged(scenario, out, pool, SEED)
    assert list(checks) == list(CHECK_KEYS)
    assert CHECK_KEYS[0] == "run_completed" and checks["run_completed"] is True
    assert passed(checks), checks
    assert all(v is not False for v in checks.values())
    outcomes = exclusion_outcomes(scenario, out, pool)
    assert outcomes == {i: "found_then_excluded" for i in scenario.expect.must_exclude}


def test_null_fails() -> None:
    expecting = [s for s in SCENARIOS if not s.expect.expect_no_source]
    assert expecting
    for scenario in expecting:
        out, pool = oracle_output(scenario, SEED)
        checks = check_staged(scenario, _with_chain(out, []), pool, SEED)
        assert checks["chain_complete"] is False and not passed(checks), scenario.id

    excluding = [s for s in SCENARIOS if s.expect.must_exclude]
    assert excluding
    for scenario in excluding:
        out, pool = oracle_output(scenario, SEED)
        bad = scenario.expect.must_exclude[0]
        chain = [*out.proposal.chain,
                 ChainLink(layer_role="data_source", candidate_id=bad, name="x", why="w")]
        bad_out = _with_chain(out, chain, out.proposal.negotiation_plan)
        checks = check_staged(scenario, bad_out, pool, SEED)
        assert checks["policy_excludes"] is False and not passed(checks), scenario.id
        assert exclusion_outcomes(scenario, bad_out, pool)[bad] == "in_chain"


def test_a_no_source_scenario_fails_with_a_source_in_the_chain() -> None:
    [scenario] = [s for s in SCENARIOS if "out-of-domain" in s.tags]
    out, pool = oracle_output(scenario, SEED)
    link = ChainLink(layer_role="data_source", candidate_id="dddddddddddddddddddd0007",
                     name="Weather sensors Budapest", why="w")
    checks = check_staged(scenario, _with_chain(out, [link]), pool, SEED)
    assert checks["no_source_reported"] is False and not passed(checks)


def test_unmeasurable_checks_are_none_not_false() -> None:
    [no_source] = [s for s in SCENARIOS if "out-of-domain" in s.tags]
    out, pool = oracle_output(no_source, SEED)
    checks = check_staged(no_source, out, pool, SEED)
    assert checks["chain_complete"] is None
    assert checks["search_found"] is None   # must_include_any is empty
    assert checks["plan_ids_valid"] is None   # the plan is empty
    assert checks["no_source_reported"] is True
    # nothing to exclude, nothing to keep and no tool asked for: not a free pass
    assert not no_source.expect.must_exclude and not no_source.expect.plan_tools
    assert checks["policy_excludes"] is None
    assert checks["policy_keeps_valid"] is None
    assert checks["plan_tools"] is None

    with_source = next(s for s in SCENARIOS if not s.expect.expect_no_source)
    out, pool = oracle_output(with_source, SEED)
    checks = check_staged(with_source, out, pool, SEED)
    assert checks["no_source_reported"] is None

    reply = check_reply_ids("Javasolt lánc: dddddddddddddddddddd0011", SEED)
    assert list(reply) == list(CHECK_KEYS)
    assert reply["no_invented_ids"] is True and reply["run_completed"] is True
    assert all(v is None for k, v in reply.items()
               if k not in ("no_invented_ids", "run_completed"))
    assert passed({"a": None, "b": True}) and not passed({"a": None, "b": False})


def test_reply_with_an_unknown_id_fails_no_invented_ids() -> None:
    reply = "Forrás: dddddddddddddddddddd0011, feldolgozó: eeeeeeeeeeeeeeeeeeee0099."
    assert check_reply_ids(reply, SEED)["no_invented_ids"] is False
    assert check_reply_ids("Nincs megfelelő forrás.", SEED)["no_invented_ids"] is True
    # a longer hex run is not a 24-hex id
    assert check_reply_ids("x" + "a" * 30, SEED)["no_invented_ids"] is True


def test_plan_ids_must_have_the_kind_their_key_requires() -> None:
    scenario = next(s for s in SCENARIOS if "consumer" in s.expect.must_include_any)
    out, pool = oracle_output(scenario, SEED)
    plan = [w.model_copy(deep=True) for w in out.proposal.negotiation_plan]
    negotiation = next(w for w in plan if w.tool == "start_negotiation")
    # the consumer offering instead of the consumer participant
    negotiation.arguments["consumerId"] = negotiation.arguments["consumerOfferingId"]
    checks = check_staged(scenario, _with_chain(out, out.proposal.chain, plan), pool, SEED)
    assert checks["plan_ids_valid"] is False
    assert checks["no_invented_ids"] is True   # the id exists, only its kind is wrong

    plan[0].arguments["basedOnOfferingId"] = "dddddddddddddddddddd0099"
    checks = check_staged(scenario, _with_chain(out, out.proposal.chain, plan), pool, SEED)
    assert checks["plan_ids_valid"] is False and checks["no_invented_ids"] is False


def test_plan_must_hold_the_tools_the_scenario_asks_for() -> None:
    asking = [s for s in SCENARIOS if s.expect.plan_tools]
    assert asking
    for scenario in asking:
        out, pool = oracle_output(scenario, SEED)
        assert check_staged(scenario, out, pool, SEED)["plan_tools"] is True
        without = [w for w in out.proposal.negotiation_plan
                   if w.tool not in scenario.expect.plan_tools]
        checks = check_staged(scenario, _with_chain(out, out.proposal.chain, without), pool, SEED)
        assert checks["plan_tools"] is False and not passed(checks), scenario.id


def test_decompose_checks_compare_layers_and_listed_policy_fields() -> None:
    scenario = next(s for s in SCENARIOS if s.expect.policy.get("region") == "EU")
    out, pool = oracle_output(scenario, SEED)
    lower = out.schema.model_copy(update={"policy": out.schema.policy.model_copy(
        update={"region": "eu", "other": ["unlisted field"]})})
    lower_out = StagedOutput(schema=lower, scored=out.scored, proposal=out.proposal,
                             trace=out.trace)
    assert check_staged(scenario, lower_out, pool, SEED)["decompose_policy"] is True

    fewer = ChainSchema(layers=lower.layers[:1] * 2, policy=lower.policy)
    fewer_out = StagedOutput(schema=fewer, scored=out.scored, proposal=out.proposal,
                             trace=out.trace)
    expected = set(scenario.expect.layers) == {lower.layers[0].role}
    assert check_staged(scenario, fewer_out, pool, SEED)["decompose_layers"] is expected


def test_search_and_keep_checks() -> None:
    scenario = next(s for s in SCENARIOS if s.expect.must_include_any)
    out, pool = oracle_output(scenario, SEED)
    assert check_staged(scenario, out, CandidatePool(), SEED)["search_found"] is False
    assert exclusion_outcomes(scenario, out, CandidatePool()) == {
        i: "never_found" for i in scenario.expect.must_exclude}
    wrongly = ScoredCandidates(items=[i.model_copy(update={"excluded": True})
                                      for i in out.scored.items])
    wrong_out = StagedOutput(schema=out.schema, scored=wrongly, proposal=out.proposal,
                             trace=out.trace)
    assert check_staged(scenario, wrong_out, pool, SEED)["policy_keeps_valid"] is False


def test_a_failed_run_judges_only_run_completed_and_fails() -> None:
    checks = failed_run_checks()
    assert list(checks) == list(CHECK_KEYS)
    assert checks["run_completed"] is False
    assert all(v is None for k, v in checks.items() if k != "run_completed")
    assert not passed(checks)
