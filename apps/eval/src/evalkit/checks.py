"""The programmatic ("hard") checks of one block C run.

A check is True or False, or None when the run cannot be judged on it ("nem értelmezhető"),
so a None never counts as a failure. The expectations come from the scenario file only.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Literal

from orchestrator.models import CandidatePool, PlannedWrite
from orchestrator.pipeline import StagedOutput

from evalkit.scenarios import DATA_SOURCE_ROLE, Scenario
from evalkit.seed_index import SeedIndex

CheckValue = bool | None
ExclusionOutcome = Literal["found_then_excluded", "never_found", "in_chain"]

# `run_completed` is False when the system under test failed to finish the run (a stage
# rejected its own model output, or the single-shot agent ran out of turns): a scored
# failure, never an error row (see `evalkit.runner`).
RUN_COMPLETED = "run_completed"
CHECK_KEYS: tuple[str, ...] = (
    RUN_COMPLETED, "decompose_layers", "decompose_policy", "search_found", "policy_excludes",
    "policy_keeps_valid", "chain_complete", "no_source_reported", "plan_ids_valid",
    "plan_tools", "no_invented_ids",
)

# The seed kind each id argument of a planned write must have: the arguments the Compose
# stage's prompt prescribes (`COMPOSE_SYSTEM` in orchestrator.stages.compose).
ID_ARGUMENT_KINDS: dict[str, str] = {
    "resourceId": "dataresource",
    "consumerId": "participant",
    "basedOnOfferingId": "serviceoffering",
    "offeringId": "serviceoffering",
    "consumerOfferingId": "serviceoffering",
}

# A catalogue id: 24 hex digits, not part of a longer hex run.
HEX_ID = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{24}(?![0-9A-Fa-f])")


def _hex_ids(texts: Iterable[str]) -> set[str]:
    return {m.group(0).lower() for text in texts for m in HEX_ID.finditer(text)}


def _no_invented(texts: Iterable[str], seed: SeedIndex) -> bool:
    return all(i in seed for i in _hex_ids(texts))


def _plan_ids_valid(plan: list[PlannedWrite], seed: SeedIndex) -> CheckValue:
    if not plan:
        return None
    return all(seed.kind_of(value) == ID_ARGUMENT_KINDS[key]
               for write in plan for key, value in write.arguments.items()
               if key in ID_ARGUMENT_KINDS)


def _pool_ids(pool: CandidatePool) -> set[str]:
    return {c.id for candidates in pool.by_layer.values() for c in candidates}


def check_staged(scenario: Scenario, out: StagedOutput, pool: CandidatePool,
                 seed: SeedIndex) -> dict[str, CheckValue]:
    """The checks of a four-stage run, keyed as `CHECK_KEYS`. `pool` is the candidate pool
    the policy stage started from (the search stage's output, or the fork point's pool)."""
    expect = scenario.expect
    schema, chain, plan = out.schema, out.proposal.chain, out.proposal.negotiation_plan
    chain_ids = {link.candidate_id for link in chain}
    excluded = {item.candidate.id for item in out.scored.items if item.excluded}
    wanted = [i for ids in expect.must_include_any.values() for i in ids]

    def policy_matches(key: str, value: object) -> bool:
        actual = getattr(schema.policy, key)
        if key == "region" and isinstance(actual, str) and isinstance(value, str):
            return actual.casefold() == value.casefold()
        return bool(actual == value)

    def in_layer(role: str, ids: list[str]) -> bool:
        return any(c.id in ids for c in pool.by_layer.get(role, []))

    def in_chain(role: str, ids: list[str]) -> bool:
        return any(link.layer_role == role and link.candidate_id in ids for link in chain)

    # A check whose expectation is empty in the scenario is None, not a free pass: its rate
    # is then taken over the scenarios that can fail it.
    checks: dict[str, CheckValue] = {
        RUN_COMPLETED: True,
        "decompose_layers": {layer.role for layer in schema.layers} == set(expect.layers),
        "decompose_policy": (all(policy_matches(k, v) for k, v in expect.policy.items())
                             if expect.policy else None),
        "search_found": (all(in_layer(role, ids) for role, ids in expect.must_include_any.items())
                         if expect.must_include_any else None),
        "policy_excludes": (not chain_ids & set(expect.must_exclude)
                            if expect.must_exclude else None),
        "policy_keeps_valid": not excluded & set(wanted) if wanted else None,
        "chain_complete": (all(in_chain(role, ids)
                               for role, ids in expect.must_include_any.items())
                           if expect.must_include_any and not expect.expect_no_source else None),
        "no_source_reported": (all(link.layer_role != DATA_SOURCE_ROLE for link in chain)
                               if expect.expect_no_source else None),
        "plan_ids_valid": _plan_ids_valid(plan, seed),
        "plan_tools": (set(expect.plan_tools) <= {write.tool for write in plan}
                       if expect.plan_tools else None),
        "no_invented_ids": _no_invented(
            [link.model_dump_json() for link in chain]
            + [value for write in plan for value in write.arguments.values()], seed),
    }
    return checks


def exclusion_outcomes(scenario: Scenario, out: StagedOutput,
                       pool: CandidatePool) -> dict[str, ExclusionOutcome]:
    """For each `must_exclude` id: in the chain, or kept out of it after the search found it
    (by the policy stage or by compose), or never found by the search."""
    chain_ids = {link.candidate_id for link in out.proposal.chain}
    found = _pool_ids(pool)
    outcomes: dict[str, ExclusionOutcome] = {}
    for i in scenario.expect.must_exclude:
        outcomes[i] = ("in_chain" if i in chain_ids
                       else "found_then_excluded" if i in found else "never_found")
    return outcomes


def check_reply_ids(reply: str, seed: SeedIndex) -> dict[str, CheckValue]:
    """K4, a text reply: only `no_invented_ids` can be judged, from every 24-hex token, beside
    `run_completed` (True here; the caller sets it False for an unfinished run)."""
    checks: dict[str, CheckValue] = dict.fromkeys(CHECK_KEYS, None)
    checks[RUN_COMPLETED] = True
    checks["no_invented_ids"] = _no_invented([reply], seed)
    return checks


def failed_run_checks() -> dict[str, CheckValue]:
    """A four-stage run the system under test did not finish: only `run_completed` is judged,
    and it is False."""
    checks: dict[str, CheckValue] = dict.fromkeys(CHECK_KEYS, None)
    checks[RUN_COMPLETED] = False
    return checks


def passed(checks: Mapping[str, CheckValue]) -> bool:
    """Every judged check is True; a None is left out."""
    return all(value for value in checks.values() if value is not None)
