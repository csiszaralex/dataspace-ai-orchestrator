"""Deterministic policy rules for the Policy stage.

Each rule inspects `candidate.raw` (the catalog document collected by Search) against the
GlobalPolicy. Missing data never fails a rule ("no data") — the LLM ranking sees the detail.
region / commercial_use are hard (exclude); pii is soft (a processing layer may fix it).
"""

from __future__ import annotations

from typing import Any

from .models import Candidate, GlobalPolicy, RuleResult

EU_COUNTRIES = {
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT",
    "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE",
    "AUSTRIA", "BELGIUM", "BULGARIA", "CROATIA", "CYPRUS", "CZECHIA", "CZECH REPUBLIC",
    "DENMARK", "ESTONIA", "FINLAND", "FRANCE", "GERMANY", "GREECE", "HUNGARY", "IRELAND",
    "ITALY", "LATVIA", "LITHUANIA", "LUXEMBOURG", "MALTA", "NETHERLANDS", "POLAND",
    "PORTUGAL", "ROMANIA", "SLOVAKIA", "SLOVENIA", "SPAIN", "SWEDEN",
}
REGION_ALIASES = {"EU": "EU", "EUROPE": "EU", "EUROPEAN UNION": "EU", "EEA": "EU"}
UNSPECIFIED_LOCATIONS = {"", "WORLD", "GLOBAL", "ANY", "N/A"}
COMMERCIAL_ACTIONS = ("commercial", "sell", "resell", "monetiz")


def _norm(value: Any) -> str:
    return str(value).strip().upper()


def _locations(raw: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for key in ("location", "country_or_region"):
        if isinstance(raw.get(key), str):
            found.append(_norm(raw[key]))
    for res in raw.get("dataResources") or []:
        if isinstance(res, dict) and isinstance(res.get("country_or_region"), str):
            found.append(_norm(res["country_or_region"]))
    return [loc for loc in found if loc not in UNSPECIFIED_LOCATIONS]


def _in_region(location: str, required: str) -> bool:
    req = REGION_ALIASES.get(required, required)
    if req == "EU":
        return location in EU_COUNTRIES or REGION_ALIASES.get(location) == "EU"
    return location == req


def rule_region(raw: dict[str, Any], policy: GlobalPolicy) -> RuleResult:
    if not policy.region:
        return RuleResult(rule="region", passed=True, detail="no region requirement")
    locations = _locations(raw)
    if not locations:
        return RuleResult(rule="region", passed=True, detail="no data")
    required = _norm(policy.region)
    bad = [loc for loc in locations if not _in_region(loc, required)]
    if bad:
        return RuleResult(
            rule="region", passed=False,
            detail=f"{', '.join(bad)} not in {required}"
        )
    return RuleResult(
        rule="region", passed=True,
        detail=f"{', '.join(locations)} in {required}"
    )


def _prohibited_actions(raw: dict[str, Any]) -> list[str]:
    actions: list[str] = []
    policies = raw.get("policy")
    if not isinstance(policies, list):
        return actions
    for entry in policies:
        odrl = entry.get("policy") if isinstance(entry, dict) else None
        if not isinstance(odrl, dict):
            continue
        for rule in odrl.get("prohibition") or []:
            if isinstance(rule, dict) and isinstance(rule.get("action"), str):
                actions.append(rule["action"].lower())
    return actions


def rule_commercial_use(raw: dict[str, Any], policy: GlobalPolicy) -> RuleResult:
    if not policy.commercial_use:
        return RuleResult(
            rule="commercial_use", passed=True,
            detail="no commercial requirement"
        )
    if not isinstance(raw.get("policy"), list):
        return RuleResult(rule="commercial_use", passed=True, detail="no data")
    hits = [a for a in _prohibited_actions(raw) if any(k in a for k in COMMERCIAL_ACTIONS)]
    if hits:
        return RuleResult(
            rule="commercial_use", passed=False,
            detail=f"prohibits {', '.join(hits)}"
        )
    return RuleResult(
        rule="commercial_use", passed=True,
        detail="no commercial prohibition"
    )


def _contains_pii(raw: dict[str, Any]) -> bool | None:
    flags: list[bool] = []
    if isinstance(raw.get("containsPII"), bool):
        flags.append(raw["containsPII"])
    for res in raw.get("dataResources") or []:
        if isinstance(res, dict) and isinstance(res.get("containsPII"), bool):
            flags.append(res["containsPII"])
    if not flags:
        return None
    return any(flags)


def rule_pii(raw: dict[str, Any], policy: GlobalPolicy) -> RuleResult:
    if policy.pii_handling in (None, "raw"):
        return RuleResult(
            rule="pii", passed=True, detail="raw PII acceptable",
            severity="soft"
        )
    pii = _contains_pii(raw)
    if pii is None:
        return RuleResult(rule="pii", passed=True, detail="no data", severity="soft")
    if pii:
        return RuleResult(
            rule="pii", passed=False, severity="soft",
            detail=f"contains PII but {policy.pii_handling} required"
        )
    return RuleResult(rule="pii", passed=True, detail="no PII", severity="soft")


def evaluate_rules(candidate: Candidate, policy: GlobalPolicy) -> list[RuleResult]:
    raw = candidate.raw
    return [
        rule_region(raw, policy),
        rule_commercial_use(raw, policy),
        rule_pii(raw, policy),
    ]


def has_hard_violation(results: list[RuleResult]) -> bool:
    return any(not r.passed and r.severity == "hard" for r in results)
