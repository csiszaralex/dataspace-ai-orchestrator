import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from catalog_stub.store import Store

SEED_DIR = Path(__file__).parent.parent / "seed"
sys.path.insert(0, str(SEED_DIR))
import build_seed  # noqa: E402  (seed/build_seed.py, not a package)


def _seed() -> dict:  # type: ignore[type-arg]
    return json.loads((SEED_DIR / "seed.json").read_text(encoding="utf-8"))


def test_committed_seed_matches_generator() -> None:
    assert _seed() == build_seed.build()
    assert json.loads((SEED_DIR / "expected.json").read_text(encoding="utf-8")) == build_seed.expected()


def test_counts_match_spec() -> None:
    s = Store(SEED_DIR / "seed.json")
    c = s.counts()
    assert c["participants"] == 13 and c["dataresources"] == 11 and c["serviceofferings"] == 15
    assert c["infrastructureservices"] == 4 and c["softwareresources"] == 8 and c["ecosystems"] == 3
    assert c["globaldatatypes"] == 5 and c["globalpurposes"] == 4 and c["usecases"] == 3


def test_references_resolve() -> None:
    s = Store(SEED_DIR / "seed.json")
    for off in s.list("serviceofferings"):
        assert s.get("participants", off["providedBy"]) is not None, off["_id"]
        for dr in off["dataResources"]:
            assert s.get("dataresources", dr) is not None, (off["_id"], dr)
        for sr in off["softwareResources"]:
            assert s.get("softwareresources", sr) is not None, (off["_id"], sr)
    for dr in s.list("dataresources"):
        assert s.get("participants", dr["producedBy"]) is not None
        assert s.get("globaldatatypes", dr["category"]) is not None
    for eco in s.list("ecosystems"):
        for m in eco["participants"]:
            assert s.get("participants", m["participant"]) is not None


def test_samples_and_policies_have_the_planned_shapes() -> None:
    s = Store(SEED_DIR / "seed.json")
    extracts = {dr["_id"]: dr["anonymized_extract"] for dr in s.list("dataresources")}
    assert extracts[build_seed.drid(8)] == ""
    assert isinstance(extracts[build_seed.drid(2)], list) and extracts[build_seed.drid(2)][0]["courseCode"]
    assert extracts[build_seed.drid(6)]["containsDirectIdentifiers"] is True
    o1 = s.get("serviceofferings", build_seed.oid(1))
    assert o1 is not None and o1["policy"][0]["usageTerms"]["commercialUse"] is False
    actions = [r["action"] for r in o1["policy"][0]["policy"]["prohibition"]]
    assert "commercialize" in actions and any(a.endswith("/trainAIModel") for a in actions)
    assert s.get("serviceofferings", build_seed.oid(4))["policy"] == []  # type: ignore[index]
    assert "usageTerms" not in s.get("serviceofferings", build_seed.oid(5))["policy"][0]  # type: ignore[index]
    assert all(r.startswith("https://w3id.org/ds4skills/rule/") for r in o1["policy"][0]["ruleRefs"])
    def prohibited(doc: dict) -> list[str]:  # type: ignore[type-arg]
        return [r["action"] for p in doc["policy"] for r in p["policy"]["prohibition"]]
    assert "commercialize" not in prohibited(s.list("infrastructureservices")[0])  # E01
    e3 = next(i for i in s.list("infrastructureservices") if i["_id"] == build_seed.iid(3))
    assert "commercialize" in prohibited(e3)


def test_search_finds_seeded_offers_by_english_and_hungarian_keywords() -> None:
    s = Store(SEED_DIR / "seed.json")
    assert s.search("grades", "data", limit=20, page=0)["offers"]["total"] >= 4
    assert s.search("kurzusjegy", "data", limit=20, page=0)["offers"]["total"] >= 1
    assert s.search("anonymization", "infrastructure", limit=20, page=0)["infrastructureServices"]["total"] == 1
    assert s.search("upskilling", "service", limit=20, page=0)["offers"]["total"] == 1


def test_tad_offering_is_a_valid_looking_catalogue_entry() -> None:
    s = Store(SEED_DIR / "seed.json")
    off = s.get("serviceofferings", build_seed.oid(11))
    assert off is not None and off["name"] == "BME VIK tárgykatalógus"
    assert off["providedBy"] == build_seed.pid(13) and off["location"] == "HU"
    assert off["containsPII"] is False and off["category"] == ["course catalogue"]
    assert off["policy"][0]["uid"] == "non-commercial"
    dr = s.get("dataresources", off["dataResources"][0])
    assert dr["license"] == ["unspecified (public university portal)"]  # entries: test_tad_entries_equal_the_scraper_datasheet_count
    assert dr["category"] == build_seed.vid(1, 5)
    sample = dr["anonymized_extract"]
    assert sample["courseCode"] == "VIMIAC04" and sample["language"] == "hu"
    assert not {"responsible", "lecturers", "authors"} & sample.keys()


def test_tad_sample_equals_the_validator_fixture() -> None:
    fixture = SEED_DIR.parents[1] / "validator" / "tests" / "fixtures" / "course_description_valid.json"
    sample = Store(SEED_DIR / "seed.json").get("dataresources", build_seed.drid(11))["anonymized_extract"]  # type: ignore[index]
    assert sample == json.loads(fixture.read_text(encoding="utf-8"))


def test_tad_expected_rows() -> None:
    exp = build_seed.expected()
    assert exp["dataResources"][build_seed.drid(11)] == {"profile": "edu:CourseDescription", "status": "VALID", "applicable": True}
    assert exp["offerings"][build_seed.oid(11)] == {"catalogueEntry": "VALID", "policies": ["VALID"]}
    assert build_seed.oid(11) in exp["hardRules"]["commercial_use_excludes"]


def test_tad_provider_joins_the_pilot_ecosystem_as_data_provider() -> None:
    s = Store(SEED_DIR / "seed.json")
    members = {m["participant"]: m["roles"] for m in s.get("ecosystems", build_seed.eid(1))["participants"]}  # type: ignore[index]
    assert members[build_seed.pid(13)] == ["Data Provider"]
    assert members[build_seed.pid(4)] == ["Service Provider"] and members[build_seed.pid(1)] == ["Data Provider"]


def test_existing_rows_keep_their_per_row_defaults() -> None:
    # a seed.json korábbi állapota tesztből nem érhető el: a refaktor által érintett két
    # soronkénti alapértéket rögzítjük az 1-10. sorra
    s = Store(SEED_DIR / "seed.json")
    for n in range(1, 11):
        dr = s.get("dataresources", build_seed.drid(n))
        assert dr["license"] == ["CC-BY-NC-4.0"]
        assert dr["entries"] == (0 if dr["anonymized_extract"] == "" else 1200)


def test_search_finds_the_tad_offering_by_hungarian_and_english_terms() -> None:
    # a route-tesztek kliense a mini seedet használja, ezért a teljes seeden a Store-on át keresünk
    s = Store(SEED_DIR / "seed.json")
    for term in ("tantárgy", "course catalogue", "syllabus"):
        ids = [o["_id"] for o in s.search(term, "data", limit=50, page=0)["offers"]["data"]]
        assert build_seed.oid(11) in ids, term
    assert s.search("skills", "all", limit=50, page=0)["offers"]["total"] >= 1
    ids = [o["_id"] for o in s.search("skills", "all", limit=50, page=0)["offers"]["data"]]
    assert build_seed.oid(11) not in ids


def test_tad_entries_equal_the_scraper_datasheet_count() -> None:
    # a magyar tárgyleírás-rekordok száma; a tad-scraper tesztje (test_data.py) ellenőrzi, hogy ez
    # megegyezik a `with_datasheet` számmal
    meta_path = SEED_DIR.parents[1] / "tad-scraper" / "data" / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    dr = Store(SEED_DIR / "seed.json").get("dataresources", build_seed.drid(11))
    assert dr is not None
    assert dr["entries"] == meta["counts"]["with_datasheet"]


def test_only_the_two_pdc_participants_have_a_dataspace_endpoint() -> None:
    endpoints = {p["_id"]: p["dataspaceEndpoint"] for p in _seed()["participants"] if p["dataspaceEndpoint"]}
    assert endpoints == {build_seed.pid(13): "http://provider-pdc:3333/",
                         build_seed.pid(10): "http://consumer-pdc:3335/"}


def test_legacy_offering_route_still_returns_resource_ids(pdc: TestClient) -> None:
    # a régi olvasó útvonal azonosítókat ad, nem URL-eket
    r = pdc.get("/v1/serviceofferings/dddddddddddddddddddd0011")
    assert r.status_code == 200
    assert r.json()["dataResources"] == [build_seed.drid(11)]
