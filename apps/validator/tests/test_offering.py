import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from validator import main
from validator.aggregator import Aggregator
from validator.catalog_client import CatalogClient
from validator.models import OverallStatus, ValidationResult
from validator.offering import build_quality_declaration, strip_jsonld, validate_offering_document
from validator.ontology_loader import OntologyLoader

DS4S = Path(__file__).parent / "fixtures" / "ds4s"


def _load(name: str) -> dict[str, Any]:
    return json.loads((DS4S / name).read_text(encoding="utf-8"))


def test_strip_jsonld_removes_context_id_type_recursively() -> None:
    doc = {"@context": "x", "@id": "y", "@type": "Z", "a": [{"@context": {}, "b": 1}],
           "c": {"@id": "q", "d": 2}}
    assert strip_jsonld(doc) == {"a": [{"b": 1}], "c": {"d": 2}}


async def test_validate_offering_document_combines_entry_and_policies() -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=None)
    result = await validate_offering_document(agg, _load("offering_populated.json"), "o1")
    assert result.offering_id == "o1"
    assert result.entry.overall_status == OverallStatus.VALID
    assert [p.overall_status for p in result.policies] == [
        OverallStatus.VALID, OverallStatus.INVALID_MISSING_REQUIRED]
    assert result.policies[1].resource_id == "o1#policy-1"
    assert result.overall_status == OverallStatus.INVALID_MISSING_REQUIRED


async def test_validate_offering_without_policies() -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=None)
    doc = {**_load("offering_populated.json"), "policy": []}
    result = await validate_offering_document(agg, doc, "o4")
    assert result.policies == []
    assert result.entry.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    assert result.overall_status == OverallStatus.INVALID_MISSING_REQUIRED


async def test_quality_declaration_self_validates() -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=None)
    grade_file = Path(__file__).parent / "fixtures" / "valid_course_grade.json"
    grade = json.loads(grade_file.read_text(encoding="utf-8"))
    verdict: ValidationResult = await agg.validate(grade, "edu:CourseGradeRecord", "r1")
    decl = build_quality_declaration(verdict, "2026-10-21T10:00:00Z", score=1.0)
    assert decl.advisory is True and decl.sample_size == 1 and decl.limitations
    assert decl.method == "structural+shacl" and decl.confidence is None
    check = await agg.validate(decl.model_dump(by_alias=True), "ds4s:QualityDeclaration", "self")
    assert check.overall_status == OverallStatus.VALID, check.shacl_violations


def _install(monkeypatch: pytest.MonkeyPatch, offerings: dict[str, Any]) -> list[str]:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        oid = req.url.path.rsplit("/", 1)[1]
        if oid in offerings:
            return httpx.Response(200, json=offerings[oid])
        return httpx.Response(404, json={"code": 404, "errorMsg": "resource not found"})

    monkeypatch.setattr(main, "_catalog", CatalogClient(
        base_url="http://localhost:8200/v1", transport=httpx.MockTransport(handler)))
    return seen


def test_validate_offering_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _install(monkeypatch, {"o1": _load("offering_populated.json")})
    r = TestClient(main.app).post("/validate/offering/o1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["offeringId"] == "o1" and body["entry"]["overallStatus"] == "VALID"
    assert [p["overallStatus"] for p in body["policies"]] == ["VALID", "INVALID_MISSING_REQUIRED"]
    assert body["overallStatus"] == "INVALID_MISSING_REQUIRED"
    assert seen == ["http://localhost:8200/v1/serviceofferings/o1?populated=true"]
    assert TestClient(main.app).post("/validate/offering/nope").status_code == 404


async def test_non_object_policy_is_reported_not_skipped() -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=None)
    base = _load("offering_populated.json")
    good = base["policy"][0]
    result = await validate_offering_document(agg, {**base, "policy": ["abc", good]}, "o5")
    assert [p.overall_status for p in result.policies] == [
        OverallStatus.INVALID_STRUCTURE, OverallStatus.VALID]
    assert result.policies[0].resource_id == "o5#policy-0"
    assert result.overall_status == OverallStatus.INVALID_STRUCTURE


async def test_single_dict_policy_is_one_result() -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=None)
    base = _load("offering_populated.json")
    result = await validate_offering_document(agg, {**base, "policy": base["policy"][0]}, "o6")
    assert [p.overall_status for p in result.policies] == [OverallStatus.VALID]
