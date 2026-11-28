"""The scenarios of block C: one YAML file each under `scenarios/`, loaded against a seed.

The loader fails loudly on an expectation that could never be checked: an id that is not in
the seed, a policy field `GlobalPolicy` does not have (or a value it rejects), a layer role
outside `LayerRole`, a scenario that expects no source and still names data sources, and two
files with the same id.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from orchestrator.models import GlobalPolicy, LayerRole, WriteTool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalkit import APP_DIR
from evalkit.seed_index import SeedIndex

SCENARIOS_DIR = APP_DIR / "scenarios"
DATA_SOURCE_ROLE: LayerRole = "data_source"


class Expectation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    layers: list[LayerRole]
    policy: dict[str, Any] = Field(default_factory=dict)  # only the listed fields are checked
    must_include_any: dict[LayerRole, list[str]] = Field(default_factory=dict)
    must_exclude: list[str] = Field(default_factory=list)
    expect_no_source: bool = False
    plan_tools: list[WriteTool] = Field(default_factory=list)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    lang: Literal["hu", "en"]
    tags: list[str]
    text: str
    expect: Expectation


def _problems(expect: Expectation, seed: SeedIndex) -> list[str]:
    problems: list[str] = []
    named = [i for ids in expect.must_include_any.values() for i in ids] + expect.must_exclude
    problems += [f"id {i} is not in the seed" for i in named if i not in seed]
    unknown = sorted(set(expect.policy) - set(GlobalPolicy.model_fields))
    problems += [f"policy field {key} is not a GlobalPolicy field" for key in unknown]
    if not unknown:
        try:
            GlobalPolicy.model_validate(expect.policy)
        except ValidationError as exc:
            problems.append(f"policy: {exc}")
    if expect.expect_no_source and expect.must_include_any.get(DATA_SOURCE_ROLE):
        problems.append("expect_no_source is true but must_include_any names data sources")
    return problems


def _load(path: Path, seed: SeedIndex) -> Scenario:
    try:
        scenario = Scenario.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ValidationError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc
    problems = _problems(scenario.expect, seed)
    if problems:
        raise ValueError(f"{path.name}: {'; '.join(problems)}")
    return scenario


def load_scenarios(directory: Path, seed: SeedIndex) -> list[Scenario]:
    """Every `*.yaml` of `directory`, sorted by file name."""
    scenarios: list[Scenario] = []
    files: dict[str, str] = {}
    for path in sorted(directory.glob("*.yaml")):
        scenario = _load(path, seed)
        if scenario.id in files:
            raise ValueError(f"{files[scenario.id]} and {path.name} share the id {scenario.id}")
        files[scenario.id] = path.name
        scenarios.append(scenario)
    return scenarios
