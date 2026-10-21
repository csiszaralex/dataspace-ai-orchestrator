"""A stub úgy viselkedik, mint az élő katalógus: minden olvasó válasz legalább az élő minta
(seed/live/*.json, 2026-10-21-i GET-ek) kulcsait hordozza, azonos JSON-típussal."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from catalog_stub import main
from catalog_stub.store import Store

LIVE = Path(__file__).parent.parent / "seed" / "live"
SEED = Path(__file__).parent.parent / "seed" / "seed.json"


def _live(name: str) -> Any:
    return json.loads((LIVE / name).read_text(encoding="utf-8"))


def _assert_superset(stub: Any, live: Any, path: str = "$") -> None:
    """Every live key exists in the stub value with the same JSON type (lists: first element)."""
    if isinstance(live, dict):
        assert isinstance(stub, dict), f"{path}: stub is {type(stub).__name__}"
        for key, value in live.items():
            assert key in stub, f"{path}.{key}: missing in stub"
            _assert_superset(stub[key], value, f"{path}.{key}")
    elif isinstance(live, list):
        assert isinstance(stub, list), f"{path}: stub is {type(stub).__name__}"
        if live and stub and isinstance(live[0], dict) and isinstance(stub[0], dict):
            _assert_superset(stub[0], live[0], f"{path}[0]")
    elif path.endswith(".anonymized_extract") and live == "":
        pass  # élő: üres sztring = nincs feltöltött minta; a mező vegyes típusú (JSON-minta is lehet)
    elif live is not None and stub is not None:
        live_t = bool if isinstance(live, bool) else int | float if isinstance(live, int | float) else type(live)
        assert isinstance(stub, live_t), f"{path}: live {type(live).__name__} vs stub {type(stub).__name__}"


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    original = main.store
    main.store = Store(SEED)
    yield TestClient(main.app)
    main.store = original  # a többi teszt a mini seedet használja


def test_search_envelope_matches_live(client: TestClient) -> None:
    stub = client.get("/v1/catalog/search", params={"rubric": "all", "search": "", "offerLimit": 3,
                                                    "organizationLimit": 1, "projectLimit": 1,
                                                    "infrastructureLimit": 2, "populated": "true"}).json()
    _assert_superset(stub, _live("search.json"))


def test_populated_offering_matches_live(client: TestClient) -> None:
    stub = client.get("/v1/serviceofferings/dddddddddddddddddddd0001", params={"populated": "true"}).json()
    live = _live("serviceoffering_populated.json")
    _assert_superset(stub, live)
    assert isinstance(stub["providedBy"], dict) and "associatedOrganisation" in stub["providedBy"]
    assert isinstance(stub["dataResources"][0], dict) and "anonymized_extract" in stub["dataResources"][0]
    assert set(stub["policy"][0]) >= set(live["policy"][0])


def test_catalog_dataresource_matches_live(client: TestClient) -> None:
    stub = client.get("/v1/catalog/dataresources/bbbbbbbbbbbbbbbbbbbb0008").json()   # no sample, like live
    live = _live("catalog_dataresource.json")
    _assert_superset(stub, live)
    assert stub["@type"] == "DataResource" and stub["anonymized_extract"] == ""


def test_infrastructure_service_matches_live(client: TestClient) -> None:
    stub = client.get("/v1/infrastructureServices/eeeeeeeeeeeeeeeeeeee0001").json()
    _assert_superset(stub, _live("infrastructureservice.json"))


def test_global_datatypes_match_live(client: TestClient) -> None:
    _assert_superset(client.get("/v1/globaldatatypes").json(), _live("globaldatatypes.json"))
