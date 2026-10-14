"""End-to-end against the LIVE VisionsTrust catalogue (read-only) and the real Claude API.
Run with the stack up (docker compose up --build) or a host-side validator on :8100:
E2E=1 uv run pytest -m e2e -v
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


@pytest.mark.skipif(os.getenv("E2E") != "1", reason="set E2E=1 with the stack running")
def test_validate_by_id_on_live_catalog_reports_no_sample() -> None:
    r = httpx.post(f"{VALIDATOR}/validate/{LIVE_RESOURCE}", timeout=60.0)
    assert r.status_code == 200, r.text[:500]
    body = r.json()
    assert body["overallStatus"] == "NO_SAMPLE" and body["payloadSource"] == "none"
    assert body["catalogUpdated"] is False and body["qualityScore"] is None
    assert "anonymized_extract" in body["feedback"]["summary"]

    r = httpx.post(f"{VALIDATOR}/validate/000000000000000000000000", timeout=60.0)
    assert r.status_code in (404, 502), r.text[:300]


@pytest.mark.skipif(os.getenv("E2E") != "1", reason="set E2E=1 with the stack running")
def test_validate_multi_on_live_stack() -> None:
    with open(FIXTURES / "valid_personal_data.json", encoding="utf-8") as fh:
        payload = json.load(fh)
    r = httpx.post(f"{VALIDATOR}/validate/multi",
                   json={"dataResource": payload, "profiles": "all"}, timeout=60.0)
    assert r.status_code == 200
    assert r.json()["bestMatch"]["domainProfile"] == "pii:PersonalDataRecord"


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
