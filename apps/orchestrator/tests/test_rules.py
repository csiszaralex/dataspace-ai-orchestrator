"""Table tests for the deterministic policy rules."""

from typing import Any

import pytest

from orchestrator.models import Candidate, GlobalPolicy
from orchestrator.rules import evaluate_rules, has_hard_violation


def _cand(raw: dict[str, Any]) -> Candidate:
    return Candidate(id="c", kind="offering", name="n", summary="s", source_tool="t", raw=raw)


def _by_rule(results: list[Any]) -> dict[str, Any]:
    return {r.rule: r for r in results}


@pytest.mark.parametrize(
    ("raw", "region", "expected"),
    [
        ({"location": "FR"}, "EU", True),          # EU member country code
        ({"location": "France"}, "EU", True),
        ({"location": "US"}, "EU", False),
        ({"location": "EU"}, "EU", True),
        ({"location": "DE"}, "DE", True),
        ({"location": "DE"}, "FR", False),
        ({}, "EU", True),                            # no data -> pass
        ({"location": "US"}, None, True),            # no requirement -> pass
        # WORLD is not a violation
        ({"dataResources": [{"country_or_region": "WORLD"}]}, "EU", True),
        ({"dataResources": [{"country_or_region": "US"}]}, "EU", False),
        # one location outside the region fails the entry, even when the entry itself is inside
        ({"location": "HU", "dataResources": [{"country_or_region": "US"}]}, "EU", False),
    ],
)
def test_region_rule(raw: dict[str, Any], region: str | None, expected: bool) -> None:
    r = _by_rule(evaluate_rules(_cand(raw), GlobalPolicy(region=region)))["region"]
    assert r.passed is expected and r.severity == "hard"


def _odrl(prohibitions: tuple[str, ...] = (), permissions: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"policy": [{"policy": {
        "prohibition": [{"action": a} for a in prohibitions],
        "permission": [{"action": a} for a in permissions],
    }}]}


@pytest.mark.parametrize(
    ("raw", "commercial", "expected"),
    [
        (_odrl(prohibitions=["commercialize"]), True, False),
        (_odrl(prohibitions=["commercial-use"]), True, False),
        (_odrl(prohibitions=["commercialize"]), False, True),
        (_odrl(permissions=["use"]), True, True),
        # a permission of the same action does not cancel the prohibition
        (_odrl(prohibitions=["commercialize"], permissions=["commercialize"]), True, False),
        ({}, True, True),
        ({"policy": "not-a-list"}, True, True),      # malformed -> no data
        (_odrl(prohibitions=["commercialize"]), None, True),
    ],
)
def test_commercial_use_rule(raw: dict[str, Any], commercial: bool | None, expected: bool) -> None:
    r = _by_rule(
        evaluate_rules(_cand(raw), GlobalPolicy(commercial_use=commercial))
    )["commercial_use"]
    assert r.passed is expected and r.severity == "hard"


@pytest.mark.parametrize(
    ("raw", "pii", "expected"),
    [
        ({"dataResources": [{"containsPII": True}]}, "anonymized", False),
        ({"dataResources": [{"containsPII": True}]}, "pseudonymized", False),
        ({"dataResources": [{"containsPII": True}]}, "raw", True),
        ({"dataResources": [{"containsPII": False}]}, "anonymized", True),
        ({"containsPII": True}, "anonymized", False),   # top-level (DataResource document)
        ({}, "anonymized", True),
        ({"dataResources": [{"containsPII": True}]}, None, True),
    ],
)
def test_pii_rule_is_soft(raw: dict[str, Any], pii: str | None, expected: bool) -> None:
    r = _by_rule(evaluate_rules(_cand(raw), GlobalPolicy(pii_handling=pii)))["pii"]  # type: ignore[arg-type]
    assert r.passed is expected and r.severity == "soft"


def test_has_hard_violation_ignores_soft_failures() -> None:
    results = evaluate_rules(
        _cand({"location": "FR", "dataResources": [{"containsPII": True}]}),
        GlobalPolicy(region="EU", pii_handling="anonymized"),
    )
    assert [r.passed for r in results] == [True, True, False]
    assert has_hard_violation(results) is False
    results = evaluate_rules(_cand({"location": "US"}), GlobalPolicy(region="EU"))
    assert has_hard_violation(results) is True


def test_rules_always_return_three_results_in_order() -> None:
    rules = [r.rule for r in evaluate_rules(_cand({}), GlobalPolicy())]
    assert rules == ["region", "commercial_use", "pii"]
