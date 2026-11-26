import json

import pytest
from fastapi.testclient import TestClient

from consumer_inbox.main import create_app

H = {
    "x-ptx-dataExchangeId": "ex1",
    "x-ptx-contractURL": "http://contract-manager:8888/contracts/c1",
}
ROWS = [
    {"courseCode": f"VIAUA00{i}", "courseName": f"Tárgy {i}", "objectives": "x" * 50}
    for i in range(5)
]


def _post(client: TestClient, exchange_id: str, body: object = ROWS) -> None:
    resp = client.post("/inbox", json=body, headers={"x-ptx-dataExchangeId": exchange_id})
    assert resp.status_code == 200


def test_records_are_summarised_without_the_body(client: TestClient) -> None:
    assert client.post("/inbox", json=ROWS, headers=H).status_code == 200
    s = client.get("/inbox/ex1").json()
    assert (
        s["recordCount"] == 5 and s["contractUrl"].endswith("/contracts/c1") and s["byteSize"] > 0
    )
    assert s["sample"] == [
        {"courseCode": f"VIAUA00{i}", "courseName": f"Tárgy {i}"} for i in range(3)
    ]
    assert "body" not in s and "objectives" not in str(s)
    assert client.get("/inbox/ex1/body").json() == ROWS


def test_denied_exchange_stub_has_no_record_count(client: TestClient) -> None:  # docs/pdc-adatcsere.md, M6
    client.post(
        "/inbox", json={"providerDataExchange": "p1"}, headers={"x-ptx-dataExchangeId": "ex2"}
    )
    s = client.get("/inbox/ex2").json()
    assert s["recordCount"] is None and s["sample"] == []


def test_header_is_required_and_unknown_is_404(client: TestClient) -> None:
    resp = client.post("/inbox", json=ROWS)
    assert resp.status_code == 400
    assert resp.json() == {"message": "missing x-ptx-dataExchangeId header"}
    assert client.get("/inbox/none").status_code == 404
    assert client.get("/inbox/none/body").status_code == 404


def test_oldest_entry_is_evicted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INBOX_MAX_ENTRIES", "2")
    client = TestClient(create_app())
    for ex in ("ex1", "ex2", "ex3"):
        _post(client, ex)
    assert client.get("/inbox/ex1").status_code == 404
    assert [s["dataExchangeId"] for s in client.get("/inbox").json()] == ["ex3", "ex2"]


def test_same_id_replaces_the_entry_and_counts_as_newest(client: TestClient) -> None:
    _post(client, "ex1", ROWS)
    _post(client, "ex2", ROWS)
    _post(client, "ex1", ROWS[:2])
    listing = client.get("/inbox").json()
    assert [s["dataExchangeId"] for s in listing] == ["ex1", "ex2"]
    assert listing[0]["recordCount"] == 2


def test_invalid_json_body_is_stored_as_is(client: TestClient) -> None:
    resp = client.post(
        "/inbox",
        content=b"not json at all",
        headers={"x-ptx-dataExchangeId": "ex4", "content-type": "text/plain"},
    )
    assert resp.status_code == 200
    s = client.get("/inbox/ex4").json()
    assert s["recordCount"] is None and s["sample"] == [] and s["byteSize"] == 15
    body = client.get("/inbox/ex4/body")
    assert body.content == b"not json at all"
    assert body.headers["content-type"].startswith("text/plain")


def test_sample_fields_come_from_env_and_missing_fields_are_skipped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INBOX_SAMPLE_FIELDS", "courseCode, credits")
    client = TestClient(create_app())
    _post(client, "ex5", [{"courseCode": "A", "courseName": "n"}, "scalar", {"credits": 3}])
    assert client.get("/inbox/ex5").json()["sample"] == [{"courseCode": "A"}, {}, {"credits": 3}]


def test_health_and_reset(client: TestClient) -> None:
    _post(client, "ex1")
    assert client.get("/health").json() == {"status": "ok", "entries": 1}
    assert client.post("/_reset").status_code == 200
    assert client.get("/health").json() == {"status": "ok", "entries": 0}
    assert client.get("/inbox").json() == []


def test_large_body_is_accepted(client: TestClient) -> None:
    rows = [{"courseCode": "A", "pad": "y" * 1000}] * 30_000  # kb. 30 MB
    assert len(json.dumps(rows)) > 25 * 1024 * 1024
    _post(client, "big", rows)
    assert client.get("/inbox/big").json()["recordCount"] == 30_000
