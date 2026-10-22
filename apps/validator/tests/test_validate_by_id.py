import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from validator import main
from validator.catalog_client import CatalogClient

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    with open(FIXTURES / name, encoding="utf-8") as fh:
        return json.load(fh)


def _install(monkeypatch: pytest.MonkeyPatch, resources: dict[str, Any], *, write: bool = False,
             base: str = "http://localhost:8200/v1",
             patch_status: int = 200) -> list[tuple[str, str, Any]]:
    calls: list[tuple[str, str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        calls.append((req.method, req.url.path, body))
        if req.method == "GET":
            rid = req.url.path.rsplit("/", 1)[1]
            if rid in resources:
                return httpx.Response(200, json=resources[rid])
            return httpx.Response(200, json={"@type": "DataResource"})
        return httpx.Response(patch_status, json={"ok": patch_status < 400})

    monkeypatch.setattr(main, "_catalog", CatalogClient(
        base_url=base, transport=httpx.MockTransport(handler), write_enabled=write))
    return calls


def test_validate_by_id_with_sample_and_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install(monkeypatch, {"r1": {"_id": "r1", "anonymized_extract":
                                          json.dumps(_load("valid_course_grade.json"))}})
    r = TestClient(main.app).post("/validate/r1", params={"profile": "edu:CourseGradeRecord"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["overallStatus"] == "VALID" and body["resourceId"] == "r1"
    assert body["payloadSource"] == "anonymized_extract"
    assert body["qualityScore"] == 1.0 and body["catalogUpdated"] is False
    assert [c[0] for c in calls] == ["GET"]


def test_validate_by_id_without_profile_uses_best_match(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, {"r2": {"_id": "r2", "anonymized_extract":
                                  [_load("valid_enrollment.json")]}})
    r = TestClient(main.app).post("/validate/r2")
    assert r.status_code == 200
    assert r.json()["domainProfile"] == "edu:EnrollmentRecord"
    assert r.json()["overallStatus"] == "VALID"


def test_validate_by_id_no_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, {"r3": {"_id": "r3", "name": "Ressources", "anonymized_extract": ""}})
    r = TestClient(main.app).post("/validate/r3", params={"profile": "edu:CourseGradeRecord"})
    assert r.status_code == 200
    body = r.json()
    assert body["overallStatus"] == "NO_SAMPLE" and body["payloadSource"] == "none"
    assert body["qualityScore"] is None and body["shaclViolations"] == []
    assert "anonymized_extract" in body["feedback"]["summary"]


def test_validate_by_id_patches_quality_only_on_stub_with_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sample = json.dumps(_load("missing_course_code.json"))
    calls = _install(monkeypatch, {"r4": {"_id": "r4", "anonymized_extract": sample}}, write=True)
    r = TestClient(main.app).post("/validate/r4", params={"profile": "edu:CourseGradeRecord"})
    assert r.status_code == 200
    assert r.json()["qualityScore"] == 0.3 and r.json()["catalogUpdated"] is True
    patch = [c for c in calls if c[0] == "PATCH"]
    assert patch == [("PATCH", "/v1/dataresources/r4", patch[0][2])]
    assert patch[0][2]["qualityScore"] == 0.3 and patch[0][2]["validatedAt"].endswith("Z")
    decl = patch[0][2]["qualityDeclaration"]
    assert decl["score"] == 0.3 and decl["status"] == "INVALID_MISSING_REQUIRED"
    assert decl["advisory"] is True and decl["profile"] == "edu:CourseGradeRecord"
    assert decl["validatedAt"] == patch[0][2]["validatedAt"]

    calls = _install(monkeypatch, {"r4": {"_id": "r4", "anonymized_extract": sample}},
                     write=True, base="https://api.visionstrust.com/v1")
    r = TestClient(main.app).post("/validate/r4", params={"profile": "edu:CourseGradeRecord"})
    assert r.json()["catalogUpdated"] is False and all(c[0] == "GET" for c in calls)


def test_validate_by_id_unknown_profile_is_422_before_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _install(monkeypatch, {"r1": {"_id": "r1", "anonymized_extract": "{}"}}, write=True)
    r = TestClient(main.app).post("/validate/r1", params={"profile": "edu:Nope"})
    assert r.status_code == 422 and "edu:Nope" in r.text
    assert calls == []


def test_validate_by_id_patch_failure_keeps_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    sample = json.dumps(_load("missing_course_code.json"))
    calls = _install(monkeypatch, {"r4": {"_id": "r4", "anonymized_extract": sample}},
                     write=True, patch_status=500)
    r = TestClient(main.app).post("/validate/r4", params={"profile": "edu:CourseGradeRecord"})
    assert r.status_code == 200, r.text
    assert r.json()["catalogUpdated"] is False and r.json()["qualityScore"] == 0.3
    assert [c[0] for c in calls] == ["GET", "PATCH"]


def test_validate_by_id_not_found_and_catalog_down(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, {})
    r = TestClient(main.app).post("/validate/nope")
    assert r.status_code == 404 and r.json()["error"] == "resource-not-found"

    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(main, "_catalog", CatalogClient(
        base_url="http://localhost:8200/v1", transport=httpx.MockTransport(down)))
    r = TestClient(main.app).post("/validate/r1")
    assert r.status_code == 502 and r.json()["error"] == "catalog-unavailable"


def test_validate_multi_route_is_not_shadowed_by_resource_id() -> None:
    r = TestClient(main.app).post(
        "/validate/multi", json={"dataResource": {"x": 1}, "profiles": "all"})
    assert r.status_code == 200 and "bestMatch" in r.json()


def test_validate_by_id_best_match_uses_record_profiles_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = FIXTURES / "ds4s" / "catalogue_entry_valid.json"
    entry = json.loads(path.read_text(encoding="utf-8"))
    _install(monkeypatch, {"r9": {"_id": "r9", "anonymized_extract": entry}})
    r = TestClient(main.app).post("/validate/r9")
    assert r.status_code == 200
    assert r.json()["domainProfile"].split(":")[0] in ("edu", "pii")   # never ds4s:*
    assert r.json()["overallStatus"] == "INVALID_SEMANTIC_MISMATCH"
