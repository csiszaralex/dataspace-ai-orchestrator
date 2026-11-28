import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from evalkit.record_sources import CATALOG_EXPECTED_FILE, CATALOG_SEED_FILE
from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
from evalkit.seed_index import DEFAULT_SEED, SeedIndex

SEED = SeedIndex.from_file()
SEED_DOC: dict[str, Any] = json.loads(CATALOG_SEED_FILE.read_text(encoding="utf-8"))
EXPECTED: dict[str, Any] = json.loads(CATALOG_EXPECTED_FILE.read_text(encoding="utf-8"))
OFFERINGS = {o["_id"]: o for o in SEED_DOC["serviceofferings"]}

# Spec 5 C: the twelve scenarios by type.
MIX = {"happy": 3, "region": 2, "commercial": 2, "pii": 2, "invalid-sample": 2,
       "out-of-domain": 1}

VALID_SCENARIO = """\
# why: test file
id: {id}
lang: hu
tags: [happy]
text: Kérés.
expect:
  layers: [data_source]
  policy: {policy}
  must_include_any:
    data_source: [{source}]
  must_exclude: [{exclude}]
  expect_no_source: {no_source}
"""


def _write(directory: Path, name: str, **fields: str) -> Path:
    values = {"id": name, "policy": "{region: EU}", "source": "dddddddddddddddddddd0001",
              "exclude": "", "no_source": "false", **fields}
    path = directory / f"{name}.yaml"
    path.write_text(VALID_SCENARIO.format(**values), encoding="utf-8")
    return path


def test_the_default_seed_is_the_catalogue_stubs_seed() -> None:
    assert DEFAULT_SEED == CATALOG_SEED_FILE
    assert SEED.kind_of("aaaaaaaaaaaaaaaaaaaa0010") == "participant"
    assert SEED.name_of("aaaaaaaaaaaaaaaaaaaa0010") == "UpskillCorp L&D Kft"
    assert SEED.kind_of("bbbbbbbbbbbbbbbbbbbb0011") == "dataresource"
    assert SEED.kind_of("dddddddddddddddddddd0011") == "serviceoffering"
    assert SEED.name_of("dddddddddddddddddddd0011") == "BME VIK tárgykatalógus"
    assert SEED.kind_of("eeeeeeeeeeeeeeeeeeee0001") == "infrastructureservice"
    assert SEED.kind_of("dddddddddddddddddddd0099") is None
    assert SEED.name_of("dddddddddddddddddddd0099") is None


def test_loader_accepts_a_valid_file(tmp_path: Path) -> None:
    _write(tmp_path, "a")
    [scenario] = load_scenarios(tmp_path, SEED)
    assert scenario.id == "a" and scenario.expect.policy == {"region": "EU"}


def test_loader_rejects_an_unknown_seed_id(tmp_path: Path) -> None:
    _write(tmp_path, "a", source="dddddddddddddddddddd0099")
    with pytest.raises(ValueError, match=r"a\.yaml.*dddddddddddddddddddd0099"):
        load_scenarios(tmp_path, SEED)
    (tmp_path / "a.yaml").unlink()
    _write(tmp_path, "b", exclude="cccccccccccccccccccc9999")
    with pytest.raises(ValueError, match=r"b\.yaml.*cccccccccccccccccccc9999"):
        load_scenarios(tmp_path, SEED)


def test_loader_rejects_an_unknown_policy_field(tmp_path: Path) -> None:
    _write(tmp_path, "a", policy="{regio: EU}")
    with pytest.raises(ValueError, match=r"a\.yaml.*regio"):
        load_scenarios(tmp_path, SEED)


def test_loader_rejects_an_invalid_policy_value(tmp_path: Path) -> None:
    _write(tmp_path, "a", policy="{pii_handling: anonymised}")
    with pytest.raises(ValueError, match=r"(?s)a\.yaml.*pii_handling"):
        load_scenarios(tmp_path, SEED)


def test_loader_rejects_a_layer_role_outside_layer_role(tmp_path: Path) -> None:
    path = _write(tmp_path, "a")
    path.write_text(path.read_text(encoding="utf-8").replace("[data_source]\n", "[storage]\n", 1),
                    encoding="utf-8")
    with pytest.raises(ValueError, match=r"a\.yaml"):
        load_scenarios(tmp_path, SEED)


def test_loader_rejects_no_source_with_expected_sources(tmp_path: Path) -> None:
    _write(tmp_path, "a", no_source="true")
    with pytest.raises(ValueError, match=r"a\.yaml.*expect_no_source"):
        load_scenarios(tmp_path, SEED)


def test_loader_rejects_duplicate_ids(tmp_path: Path) -> None:
    _write(tmp_path, "a")
    _write(tmp_path, "b", id="a")
    with pytest.raises(ValueError, match=r"a\.yaml.*b\.yaml"):
        load_scenarios(tmp_path, SEED)


def test_the_twelve_scenarios_load_and_match_the_mix() -> None:
    scenarios = load_scenarios(SCENARIOS_DIR, SEED)
    assert len(scenarios) == 12
    assert len({s.id for s in scenarios}) == 12
    assert Counter(tag for s in scenarios for tag in s.tags) == MIX
    happy = [s for s in scenarios if "happy" in s.tags]
    assert sorted(s.lang for s in happy) == ["en", "hu", "hu"]
    commercial = [s for s in scenarios if "commercial" in s.tags]
    assert [s.expect.expect_no_source for s in commercial].count(True) == 1
    [outside] = [s for s in scenarios if "out-of-domain" in s.tags]
    assert outside.expect.expect_no_source and not outside.expect.must_include_any


def test_every_scenario_file_says_why() -> None:
    for path in sorted(SCENARIOS_DIR.glob("*.yaml")):
        assert "# why:" in path.read_text(encoding="utf-8"), path.name


def test_no_dash_inside_the_scenario_texts() -> None:
    for scenario in load_scenarios(SCENARIOS_DIR, SEED):
        assert "–" not in scenario.text and "—" not in scenario.text, scenario.id


def _resource_status(offering_id: str) -> list[str]:
    return [EXPECTED["dataResources"][r]["status"]
            for r in OFFERINGS[offering_id]["dataResources"]]


def test_invalid_sample_scenarios_exclude_an_offering_with_an_invalid_resource() -> None:
    for scenario in load_scenarios(SCENARIOS_DIR, SEED):
        if "invalid-sample" in scenario.tags:
            assert any("INVALID_MISSING_REQUIRED" in _resource_status(i)
                       for i in scenario.expect.must_exclude if i in OFFERINGS), scenario.id


def test_hard_rule_scenarios_exclude_what_expected_json_excludes() -> None:
    rules = {"region": EXPECTED["hardRules"]["region_EU_excludes"],
             "commercial": EXPECTED["hardRules"]["commercial_use_excludes"]}
    for scenario in load_scenarios(SCENARIOS_DIR, SEED):
        for tag, excluded in rules.items():
            if tag in scenario.tags:
                assert scenario.expect.must_exclude, scenario.id
                assert set(scenario.expect.must_exclude) <= set(excluded), scenario.id


def test_expected_sources_are_valid_and_not_hard_excluded() -> None:
    rules = EXPECTED["hardRules"]
    for scenario in load_scenarios(SCENARIOS_DIR, SEED):
        policy = scenario.expect.policy
        for role, ids in scenario.expect.must_include_any.items():
            for i in ids:
                if str(policy.get("region", "")).upper() == "EU":
                    assert i not in rules["region_EU_excludes"], (scenario.id, i)
                if policy.get("commercial_use") is True:
                    assert i not in rules["commercial_use_excludes"], (scenario.id, i)
                if role == "data_source":
                    assert set(_resource_status(i)) == {"VALID"}, (scenario.id, i)
            assert role in scenario.expect.layers, (scenario.id, role)
