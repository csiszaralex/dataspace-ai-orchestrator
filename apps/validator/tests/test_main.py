"""Integration tests for the FastAPI app."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from validator.main import app

client = TestClient(app)
FIXTURES = Path(__file__).parent / "fixtures"


def test_health_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_unit_suite_runs_with_ai_disabled() -> None:
    from validator import main as m

    assert m.AI_ENABLED is False
    assert client.get("/health").json()["ai_enabled"] is False


def test_profiles_endpoint_lists_education() -> None:
    response = client.get("/profiles")
    assert response.status_code == 200
    assert "edu:CourseGradeRecord" in response.json()["profiles"]
    assert response.json()["kinds"]["ds4s:CatalogueEntry"] == "document"
    assert response.json()["kinds"]["edu:CourseGradeRecord"] == "record"


def test_validate_valid_payload_returns_valid() -> None:
    with open(FIXTURES / "valid_course_grade.json", encoding="utf-8") as fh:
        payload = json.load(fh)
    response = client.post(
        "/validate",
        json={
            "dataResource": payload,
            "domainProfile": "edu:CourseGradeRecord",
            "resourceId": "r-test",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["overallStatus"] == "VALID"
    assert body["shaclConforms"] is True


def test_validate_missing_field_returns_violations() -> None:
    with open(FIXTURES / "missing_course_code.json", encoding="utf-8") as fh:
        payload = json.load(fh)
    response = client.post(
        "/validate",
        json={
            "dataResource": payload,
            "domainProfile": "edu:CourseGradeRecord",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["overallStatus"] == "INVALID_MISSING_REQUIRED"
    paths = [v["path"] for v in body["shaclViolations"]]
    assert any("courseCode" in p for p in paths)


def test_validate_returns_500_when_shapes_are_broken(monkeypatch: pytest.MonkeyPatch) -> None:
    from pyshacl.errors import ReportableRuntimeError

    from validator.layers import shacl_validation

    def boom(*_: object, **__: object) -> None:
        raise ReportableRuntimeError("meta-SHACL failed")

    monkeypatch.setattr(shacl_validation, "validate", boom)
    response = client.post(
        "/validate",
        json={"dataResource": {"courseName": "X"}, "domainProfile": "edu:CourseGradeRecord"},
    )
    assert response.status_code == 500
    assert response.json() == {"error": "shapes-error", "message": "meta-SHACL failed"}


def test_validate_multi_endpoint_best_match() -> None:
    with open(FIXTURES / "valid_enrollment.json", encoding="utf-8") as fh:
        payload = json.load(fh)
    response = client.post("/validate/multi", json={"dataResource": payload, "profiles": "all"})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "best-match"
    assert body["bestMatch"]["domainProfile"] == "edu:EnrollmentRecord"
    assert body["overallStatus"] == "VALID"
    assert {r["domainProfile"] for r in body["results"]} == {
        "edu:CourseGradeRecord", "edu:EnrollmentRecord", "pii:PersonalDataRecord",
        "edu:CourseDescription",
    }
