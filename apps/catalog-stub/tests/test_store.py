from catalog_stub.store import Store

OFF = "dddddddddddddddddddd0001"
DR = "bbbbbbbbbbbbbbbbbbbb0001"
P1 = "aaaaaaaaaaaaaaaaaaaa0001"


def test_seed_loads_and_counts(store: Store) -> None:
    assert store.counts() == {
        "participants": 2, "serviceofferings": 1, "dataresources": 2, "softwareresources": 0,
        "infrastructureservices": 1, "ecosystems": 1, "globaldatatypes": 1, "globalpurposes": 1,
        "usecases": 1, "negotiations": 0,
    }
    assert store.default_participant == P1


def test_get_returns_copy_and_none_for_unknown(store: Store) -> None:
    a = store.get("dataresources", DR)
    assert a is not None and a["name"].startswith("BME")
    a["name"] = "mutated"
    assert store.get("dataresources", DR)["name"] != "mutated"  # type: ignore[index]
    assert store.get("dataresources", "000000000000000000000000") is None


def test_insert_assigns_id_and_timestamps(store: Store) -> None:
    doc = store.insert("serviceofferings", {"name": "New", "description": "d"})
    assert len(doc["_id"]) == 24 and doc["createdAt"].endswith("Z") and doc["__v"] == 0
    assert store.get("serviceofferings", doc["_id"]) == doc


def test_patch_merges_and_bumps_updated_at(store: Store) -> None:
    before = store.get("dataresources", DR)
    after = store.patch("dataresources", DR, {"qualityScore": 0.7, "_id": "ignored"})
    assert after is not None and after["qualityScore"] == 0.7 and after["_id"] == DR
    assert after["updatedAt"] >= before["updatedAt"]  # type: ignore[index]
    assert store.patch("dataresources", "000000000000000000000000", {"x": 1}) is None


def test_populate_offering_expands_references(store: Store) -> None:
    doc = store.populate_offering(store.get("serviceofferings", OFF))  # type: ignore[arg-type]
    assert doc["providedBy"]["_id"] == P1 and doc["provider"]["legalName"].startswith("BME")
    assert [d["_id"] for d in doc["dataResources"]] == [DR, "bbbbbbbbbbbbbbbbbbbb0002"]
    assert doc["dataResources"][0]["anonymized_extract"]["courseCode"] == "VIMIAC20"


def test_search_filters_by_text_and_rubric(store: Store) -> None:
    all_hits = store.search("", "all", limit=10, page=0)
    assert all_hits["offers"]["total"] == 1 and all_hits["organizations"]["total"] == 2
    assert all_hits["infrastructureServices"]["total"] == 1 and all_hits["projects"]["total"] == 1
    grades = store.search("GRADES", "data", limit=10, page=0)
    assert grades["offers"]["total"] == 1 and grades["offers"]["data"][0]["_id"] == OFF
    assert grades["infrastructureServices"]["data"] == [] and grades["organizations"]["data"] == []
    anon = store.search("anonim", "infrastructure", limit=10, page=0)
    assert anon["infrastructureServices"]["total"] == 1 and anon["offers"]["data"] == []
    none = store.search("weather", "all", limit=10, page=0)
    assert none["offers"]["total"] == 0
    paged = store.search("", "all", limit=1, page=1)
    assert paged["organizations"]["page"] == 1 and len(paged["organizations"]["data"]) == 1


def test_reset_restores_seed(store: Store) -> None:
    store.insert("negotiations", {"provider": "a"})
    store.patch("dataresources", DR, {"qualityScore": 0.1})
    store.reset()
    assert store.counts()["negotiations"] == 0
    assert "qualityScore" not in store.get("dataresources", DR)  # type: ignore[operator]


def test_search_is_token_based_on_the_full_seed() -> None:
    from pathlib import Path

    seed = Path(__file__).resolve().parents[1] / "seed" / "seed.json"
    full = Store(seed)

    def ids(q: str) -> list[str]:
        return [o["_id"] for o in full.search(q, "all", limit=50, page=0)["offers"]["data"]]

    assert ids("anonimizált tanulási rekordok") == []
    assert ids("grades legacy") == ["dddddddddddddddddddd0004"]
    assert len(ids("learning records")) >= 4
