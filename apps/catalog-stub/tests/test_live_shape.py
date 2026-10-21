import json
from typing import Any

from fastapi.testclient import TestClient

from catalog_stub.live_defaults import LIVE_DIR


def _kind(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return "null"


def assert_superset(stub: Any, live: Any, path: str = "$") -> None:
    if live is None:
        return  # untyped in the live sample
    assert _kind(stub) == _kind(live), f"{path}: {_kind(stub)} != {_kind(live)}"
    if isinstance(live, dict):
        for key, value in live.items():
            assert key in stub, f"{path}.{key} missing"
            assert_superset(stub[key], value, f"{path}.{key}")
    elif isinstance(live, list) and live and stub:
        if isinstance(live[0], dict) and isinstance(stub[0], dict):
            assert_superset(stub[0], live[0], f"{path}[0]")


def test_post_offering_response_covers_live_offering_keys(client: TestClient) -> None:
    live = json.loads((LIVE_DIR / "serviceoffering_populated.json").read_text(encoding="utf-8"))
    for ref in ("providedBy", "dataResources", "softwareResources", "provider"):
        live.pop(ref, None)
    r = client.post("/v1/serviceofferings", json={
        "name": "Új ajánlat", "description": "leírás", "location": "HU",
    })
    assert r.status_code == 201
    assert_superset(r.json(), live)
    got = client.get(f"/v1/serviceofferings/{r.json()['_id']}").json()
    assert_superset(got, live)
