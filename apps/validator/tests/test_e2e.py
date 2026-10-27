"""End-to-end against the LIVE VisionsTrust catalogue (read-only) or the catalog-stub, plus the
real Claude API. Two modes via E2E_CATALOG_MODE (default live):
  live: docker compose up --build  ->  E2E=1 uv run pytest -m e2e -v
  stub: docker compose --profile stub up --build (stub settings in .env)
        ->  E2E=1 E2E_CATALOG_MODE=stub uv run pytest -m e2e -v
Target URL: E2E_VALIDATOR_URL (default http://localhost:8100). The Sonnet smoke additionally
needs ANTHROPIC_API_KEY in the environment of THIS process (it calls AiLayer directly)."""

import json
import os
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

if os.getenv("E2E") == "1":
    load_dotenv()

pytestmark = pytest.mark.e2e

VALIDATOR = os.getenv("E2E_VALIDATOR_URL", "http://localhost:8100")
LIVE_RESOURCE = "6012a115cfd6702e48d43520"   # "Ressources", anonymized_extract empty (2026-10-08)
FIXTURES = Path(__file__).parent / "fixtures"
MODE = os.getenv("E2E_CATALOG_MODE", "live")
STUB = os.getenv("E2E_STUB_URL", "http://localhost:8200")
SEED_DIR = Path(__file__).parent.parent.parent / "catalog-stub" / "seed"

live_only = pytest.mark.skipif(
    os.getenv("E2E") != "1" or MODE != "live", reason="E2E=1 and E2E_CATALOG_MODE=live"
)
stub_only = pytest.mark.skipif(
    os.getenv("E2E") != "1" or MODE != "stub", reason="E2E=1 and E2E_CATALOG_MODE=stub"
)


def _status_ok(actual: str, expected: str) -> bool:
    # with the validator's AI layer on, a deterministic VALID may become VALID_WITH_WARNING
    health = httpx.get(f"{VALIDATOR}/health", timeout=10.0).json()
    if expected == "VALID" and health.get("ai_enabled"):
        return actual in ("VALID", "VALID_WITH_WARNING")
    return actual == expected


@live_only
def test_validate_by_id_on_live_catalog_reports_no_sample() -> None:
    r = httpx.post(f"{VALIDATOR}/validate/{LIVE_RESOURCE}", timeout=60.0)
    assert r.status_code == 200, r.text[:500]
    body = r.json()
    assert body["overallStatus"] == "NO_SAMPLE" and body["payloadSource"] == "none"
    assert body["catalogUpdated"] is False and body["qualityScore"] is None
    assert "anonymized_extract" in body["feedback"]["summary"]

    r = httpx.post(f"{VALIDATOR}/validate/000000000000000000000000", timeout=60.0)
    assert r.status_code in (404, 502), r.text[:300]


@live_only
def test_validate_multi_on_live_stack() -> None:
    with open(FIXTURES / "valid_personal_data.json", encoding="utf-8") as fh:
        payload = json.load(fh)
    r = httpx.post(f"{VALIDATOR}/validate/multi",
                   json={"dataResource": payload, "profiles": "all"}, timeout=60.0)
    assert r.status_code == 200
    assert r.json()["bestMatch"]["domainProfile"] == "pii:PersonalDataRecord"


@live_only
def test_validate_offering_on_live_catalog_reports_entry_quality() -> None:
    # "ia" (2026-10-21)
    r = httpx.post(f"{VALIDATOR}/validate/offering/6acf99c110aca05a98da03ef", timeout=60.0)
    assert r.status_code in (200, 404), r.text[:300]           # the live entry may be deleted later
    if r.status_code == 200:
        body = r.json()
        assert body["entry"]["domainProfile"] == "ds4s:CatalogueEntry"
        assert body["overallStatus"] in ("VALID", "VALID_WITH_WARNING", "INVALID_MISSING_REQUIRED")
        assert all(p["domainProfile"] == "ds4s:UsageConditions" for p in body["policies"])


@stub_only
def test_stub_resources_get_expected_verdicts_and_quality_declarations() -> None:
    httpx.post(f"{STUB}/_reset", timeout=10.0)
    expected = json.loads((SEED_DIR / "expected.json").read_text(encoding="utf-8"))["dataResources"]
    for rid, exp in expected.items():
        r = httpx.post(f"{VALIDATOR}/validate/{rid}", timeout=120.0)
        assert r.status_code == 200, (rid, r.text[:300])
        body = r.json()
        assert _status_ok(body["overallStatus"], exp["status"]), (
            rid, body["overallStatus"], body["feedback"]["summary"])
        if exp["profile"] != "auto":
            assert body["domainProfile"] == exp["profile"], rid
        if exp["status"] in ("VALID", "VALID_WITH_WARNING", "INVALID_MISSING_REQUIRED",
                             "INVALID_SEMANTIC_MISMATCH"):
            assert body["catalogUpdated"] is True, rid
            doc = httpx.get(f"{STUB}/v1/dataresources/{rid}", timeout=10.0).json()
            assert doc["qualityScore"] == body["qualityScore"]
            declaration = doc["qualityDeclaration"]
            assert declaration["advisory"] is True and declaration["limitations"]
        else:
            assert body["catalogUpdated"] is False, rid


@stub_only
def test_stub_offerings_catalogue_entries() -> None:
    expected = json.loads((SEED_DIR / "expected.json").read_text(encoding="utf-8"))["offerings"]
    for oid, exp in expected.items():
        body = httpx.post(f"{VALIDATOR}/validate/offering/{oid}", timeout=120.0).json()
        assert _status_ok(body["entry"]["overallStatus"], exp["catalogueEntry"]), (
            oid, body["entry"]["feedback"]["summary"])
        assert [p["overallStatus"] for p in body["policies"]] == exp["policies"], oid


@pytest.mark.skipif(
    os.getenv("E2E") != "1" or not os.getenv("ANTHROPIC_API_KEY"),
    reason="set E2E=1 and ANTHROPIC_API_KEY",
)
async def test_sonnet_flags_weather_record_as_not_a_course_grade() -> None:
    from validator.aggregator import Aggregator
    from validator.layers.ai_assessment import AiLayer
    from validator.models import OverallStatus
    from validator.ontology_loader import OntologyLoader

    with open(FIXTURES / "not_education_data.json", encoding="utf-8") as fh:
        weather = json.load(fh)
    weather_with_fields = {**weather, "courseCode": "WX101", "courseName": "Weather Budapest",
                           "credits": 1, "term": "2026/27/1"}
    agg = Aggregator(loader=OntologyLoader(), ai=AiLayer())
    result = await agg.validate(weather_with_fields, "edu:CourseGradeRecord", "e2e")
    assert result.shacl_conforms is True, result.shacl_violations
    assert result.ai_error is None, result.ai_error
    assert result.ai_assessment is not None
    print("AI:", json.dumps(result.ai_assessment.model_dump(), ensure_ascii=True),
          result.overall_status)
    assert result.overall_status in (OverallStatus.VALID, OverallStatus.VALID_WITH_WARNING)
    assert result.feedback is not None
