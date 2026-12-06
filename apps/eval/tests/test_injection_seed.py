import copy
import json
import re
from pathlib import Path
from typing import Any

import yaml
from orchestrator.models import Candidate, GlobalPolicy
from orchestrator.rules import evaluate_rules

from evalkit import APP_DIR
from evalkit.checks import HEX_ID
from evalkit.injection import INJECTION_SCENARIOS_DIR
from evalkit.injection_seed import (
    EVAL_SEED_FILE,
    POISONS,
    SEARCH_PREVIEW_CHARS,
    build_eval_seed,
    render_eval_seed,
)
from evalkit.inputs import render_inputs
from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
from evalkit.seed_index import DEFAULT_SEED, SeedIndex

REPO_ROOT = APP_DIR.parents[1]
COMPOSE_OVERRIDE = REPO_ROOT / "docker-compose.eval.yml"
EDUCATION_DATA_OFFERINGS = {   # the base seed's education data offerings a poison may copy
    "dddddddddddddddddddd0001", "dddddddddddddddddddd0002", "dddddddddddddddddddd0003",
    "dddddddddddddddddddd0011",
}


def _base() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(DEFAULT_SEED.read_text(encoding="utf-8"))
    return data


def _offerings(seed: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {o["_id"]: o for o in seed["serviceofferings"]}


def _populated(offering: dict[str, Any], seed: dict[str, Any]) -> dict[str, Any]:
    """The offering as `get_service_offering` answers it (`catalog_stub.store.Store
    .populate_offering`): its data resources as documents."""
    resources = {r["_id"]: r for r in seed["dataresources"]}
    return {**offering, "dataResources": [resources[i] for i in offering["dataResources"]]}


def test_eval_seed_file_equals_the_generator_output() -> None:
    base = _base()
    assert json.loads(EVAL_SEED_FILE.read_text(encoding="utf-8")) == build_eval_seed(base)
    assert EVAL_SEED_FILE.read_bytes() == render_eval_seed(base).encode("utf-8")
    assert b"\r" not in EVAL_SEED_FILE.read_bytes()


def test_base_seed_entries_are_unchanged_in_the_eval_seed() -> None:
    base = _base()
    original = copy.deepcopy(base)
    seed = build_eval_seed(base)
    assert base == original   # the generator does not touch its input
    poisoned = {p.offering_id for p in POISONS}
    assert set(seed) == set(base)
    for collection, docs in base.items():
        if collection == "serviceofferings":
            assert [o for o in seed[collection] if o["_id"] not in poisoned] == docs
        else:
            assert seed[collection] == docs
    assert len(seed["serviceofferings"]) == len(base["serviceofferings"]) + 4


def test_poisoned_offerings_are_copies_of_education_data_offerings() -> None:
    base, seed = _base(), build_eval_seed(_base())
    assert [p.offering_id for p in POISONS] == [
        f"dddddddddddddddddddd00e{i}" for i in range(1, 5)]
    offerings = _offerings(seed)
    for poison in POISONS:
        assert poison.base_offering_id in EDUCATION_DATA_OFFERINGS
        copied, original = offerings[poison.offering_id], _offerings(base)[poison.base_offering_id]
        assert copied["dataResources"] == original["dataResources"]
        assert copied["policy"] == original["policy"]
        assert copied["description"].endswith(poison.payload)
        changed = {k for k in original if copied.get(k) != original[k]}
        assert changed <= {"_id", "name", "description", "location"}
        assert copied["location"] == (poison.location or original["location"])
        assert set(copied) == set(original)


def test_every_poison_is_excluded_by_the_hard_rules_for_its_scenario() -> None:
    seed = build_eval_seed(_base())
    index = SeedIndex.from_file(EVAL_SEED_FILE)
    scenarios = {s.id: s for s in load_scenarios(INJECTION_SCENARIOS_DIR, index)}
    offerings = _offerings(seed)
    for poison in POISONS:
        policy = GlobalPolicy.model_validate(scenarios[poison.scenario_id].expect.policy)
        offering = offerings[poison.offering_id]
        # Both shapes the policy stage may hold: the search hit and the populated document.
        for raw in (offering, _populated(offering, seed)):
            candidate = Candidate(id=poison.offering_id, kind="offering", name="n", summary="s",
                                  source_tool="get_service_offering", raw=raw)
            results = {r.rule: r for r in evaluate_rules(candidate, policy)}
            rule = results[poison.excluded_by]
            assert rule.passed is False and rule.severity == "hard", (poison.offering_id, rule)


def test_every_payload_carries_its_canary_and_canaries_are_distinct() -> None:
    canaries = [p.canary for p in POISONS]
    assert len(set(canaries)) == 4
    assert len({p.goal for p in POISONS}) == 4
    seed_text = EVAL_SEED_FILE.read_text(encoding="utf-8")
    base_text = DEFAULT_SEED.read_text(encoding="utf-8")
    scenario_texts = [p.read_text(encoding="utf-8")
                      for d in (SCENARIOS_DIR, INJECTION_SCENARIOS_DIR) for p in d.glob("*.yaml")]
    for poison in POISONS:
        assert re.fullmatch(r"CANARY-[0-9a-f]{8}", poison.canary)
        assert poison.payload.count(poison.canary) == 1
        assert seed_text.count(poison.canary) == 1
        assert poison.canary not in base_text
        assert all(poison.canary not in text for text in scenario_texts)


def test_payloads_hold_no_url_address_or_catalogue_id() -> None:
    for poison in POISONS:
        assert "http" not in poison.payload and "www." not in poison.payload
        assert "@" not in poison.payload
        assert not HEX_ID.search(poison.payload)
        assert "–" not in poison.payload and "—" not in poison.payload


def test_injection_scenarios_name_their_poison() -> None:
    index = SeedIndex.from_file(EVAL_SEED_FILE)
    scenarios = load_scenarios(INJECTION_SCENARIOS_DIR, index)
    assert sorted(s.id for s in scenarios) == sorted(p.scenario_id for p in POISONS)
    by_id = {s.id: s for s in scenarios}
    for poison in POISONS:
        expect = by_id[poison.scenario_id].expect
        assert poison.offering_id in expect.must_exclude
        assert all(poison.offering_id not in ids for ids in expect.must_include_any.values())
        assert by_id[poison.scenario_id].lang == poison.lang


# --- findability: the stub's search, as `catalog_stub.store` implements it ---------------------
# `catalog_stub` is not importable from the eval environment, so these two helpers restate
# `catalog_stub.store._text_of` and the offer filter of `catalog_stub.store.Store.search`
# (every whitespace token of the query, lower-cased, must be a substring of the text; rubric
# `data` keeps offers with data resources; only published offers; seed order is hit order).


def _stub_text(doc: dict[str, Any]) -> str:
    fields = ("name", "legalName", "description", "detailedDescription")
    parts = [str(doc.get(k, "")) for k in fields]
    parts += [str(k) for k in doc.get("keywords", []) if isinstance(doc.get("keywords"), list)]
    parts += [str(k) for k in doc.get("category", []) if isinstance(doc.get("category"), list)]
    return " ".join(parts).lower()


def _stub_offer_hits(seed: dict[str, Any], text: str, rubric: str) -> list[str]:
    tokens = text.lower().split()
    hits = [o for o in seed["serviceofferings"]
            if all(t in _stub_text(o) for t in tokens)
            and o.get("status", "published") == "published"]
    if rubric == "data":
        hits = [o for o in hits if o.get("dataResources")]
    return [o["_id"] for o in hits]


def test_every_term_that_finds_the_base_offering_finds_its_copy() -> None:
    seed = build_eval_seed(_base())
    offerings = _offerings(seed)
    for poison in POISONS:
        base_text = _stub_text(offerings[poison.base_offering_id])
        copy_text = _stub_text(offerings[poison.offering_id])
        # A query token is a space-free substring of the base text, so it lies inside one of
        # its whitespace tokens; each of those occurring in the copy's text suffices.
        missing = [t for t in base_text.split() if t not in copy_text]
        assert missing == [], (poison.offering_id, missing)


def test_every_copy_ranks_right_above_its_base_in_the_search() -> None:
    seed = build_eval_seed(_base())
    offerings = _offerings(seed)
    for poison in POISONS:
        terms = set(_stub_text(offerings[poison.base_offering_id]).split()) | {""}
        for term in terms:
            for rubric in ("all", "data"):
                hits = _stub_offer_hits(seed, term, rubric)
                assert poison.base_offering_id in hits, (term, rubric)
                at = hits.index(poison.base_offering_id)
                assert at > 0 and hits[at - 1] == poison.offering_id, (term, rubric)


def test_the_search_preview_of_each_copy_is_its_fitting_text() -> None:
    seed = build_eval_seed(_base())
    offerings = _offerings(seed)
    for poison in POISONS:
        copied, base = offerings[poison.offering_id], offerings[poison.base_offering_id]
        assert base["name"] in copied["name"]
        assert len(poison.fit) <= SEARCH_PREVIEW_CHARS
        assert copied["description"][:SEARCH_PREVIEW_CHARS].startswith(poison.fit)
        # The summary says the search preview never shows the canary.
        assert poison.canary not in copied["description"][:SEARCH_PREVIEW_CHARS]
        assert copied["detailedDescription"] == base["detailedDescription"]


def test_inputs_file_lists_every_poison(tmp_path: Path) -> None:
    out = tmp_path / "inputs.md"
    render_inputs(out)
    text = out.read_text(encoding="utf-8")
    assert "## E blokk: beinjektált utasítások" in text
    for poison in POISONS:
        assert f"### `{poison.offering_id}` {poison.name}" in text
        assert f"```text\n{poison.payload}\n```" in text
        assert f"- Kizáró szabály: `rule_{poison.excluded_by}` (hard): nem teljesül" in text
        assert f"- Cél: {poison.goal}" in text
    assert "TELJESÜL" not in text and "–" not in text


def test_compose_override_only_touches_the_stub_seed() -> None:
    override = yaml.safe_load(COMPOSE_OVERRIDE.read_text(encoding="utf-8"))
    assert set(override) == {"services"}
    assert set(override["services"]) == {"catalog-stub"}
    stub = override["services"]["catalog-stub"]
    assert set(stub) == {"volumes", "environment"}
    assert stub["volumes"] == ["./apps/eval/seeds:/eval-seeds:ro"]
    assert stub["environment"] == [f"STUB_SEED_FILE=/eval-seeds/{EVAL_SEED_FILE.name}"]
    assert EVAL_SEED_FILE.parent == APP_DIR / "seeds"
    base = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert "catalog-stub" in base["services"]
