"""edu:CourseDescription: the course-description record profile (tad-scraper course records)."""

import json
from pathlib import Path
from typing import Any

import pytest

from validator.aggregator import Aggregator
from validator.catalog_client import extract_sample
from validator.models import OverallStatus, ValidationResult
from validator.multi import validate_multi
from validator.ontology_loader import OntologyLoader

FIXTURES = Path(__file__).parent / "fixtures"
SEED_DIR = Path(__file__).parent.parent.parent / "catalog-stub" / "seed"
PROFILE = "edu:CourseDescription"


def _loader() -> OntologyLoader:
    return OntologyLoader()


def _aggregator() -> Aggregator:
    return Aggregator(loader=_loader())


def _valid() -> dict[str, Any]:
    with open(FIXTURES / "course_description_valid.json", encoding="utf-8") as fh:
        return json.load(fh)


async def _validate(record: dict[str, Any], profile: str = PROFILE) -> ValidationResult:
    return await _aggregator().validate(record, profile, "c1")


async def test_valid_course_record_is_valid() -> None:
    result = await _validate(_valid())
    assert result.overall_status is OverallStatus.VALID and result.shacl_violations == []


@pytest.mark.parametrize(
    "field", ["courseCode", "courseName", "language", "credits", "department", "sourceUrl"]
)
async def test_each_required_field_is_required(field: str) -> None:
    record = _valid()
    del record[field]
    result = await _validate(record)
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in result.shacl_violations] == [f"edu:{field}"]


@pytest.mark.parametrize("credits", [-1, 31])
async def test_credits_out_of_range_is_invalid(credits: int) -> None:
    result = await _validate({**_valid(), "credits": credits})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [(v.path, v.value) for v in result.shacl_violations] == [("edu:credits", str(credits))]


async def test_zero_credits_is_valid() -> None:
    result = await _validate({**_valid(), "credits": 0})
    assert result.overall_status is OverallStatus.VALID


async def test_missing_objectives_and_syllabus_only_warn() -> None:
    # Warning-severity results do not break conformance (run_shacl uses allow_warnings=True), and
    # without the AI layer the aggregator keeps such a result VALID, as the ds4s
    # test_warnings_do_not_break_validity asserts; VALID_WITH_WARNING only comes from the AI layer.
    record = _valid()
    del record["objectives"]
    del record["syllabus"]
    result = await _validate(record)
    assert result.overall_status is OverallStatus.VALID and result.shacl_conforms is True
    assert sorted((v.path, v.severity) for v in result.shacl_violations) == [
        ("edu:objectives", "Warning"), ("edu:syllabus", "Warning")]
    assert result.feedback is not None and "2 figyelmeztetéssel" in result.feedback.summary


async def test_unknown_language_is_invalid() -> None:
    result = await _validate({**_valid(), "language": "de"})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [(v.path, v.value) for v in result.shacl_violations] == [("edu:language", "de")]


async def test_source_url_must_be_http() -> None:
    result = await _validate({**_valid(), "sourceUrl": "ftp://example.org/x"})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in result.shacl_violations] == ["edu:sourceUrl"]


async def test_every_value_of_a_list_field_is_checked() -> None:
    # a JSON array becomes one triple per element, so sh:in applies to each programme
    result = await _validate({**_valid(), "programmes": ["bsc", "mba"]})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [(v.path, v.value) for v in result.shacl_violations] == [("edu:programmes", "mba")]


async def test_non_string_learning_outcome_is_invalid() -> None:
    result = await _validate({**_valid(), "learningOutcomes": ["szöveg", 7]})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [(v.path, v.value) for v in result.shacl_violations] == [("edu:learningOutcomes", "7")]


async def test_negative_total_hours_is_invalid() -> None:
    result = await _validate({**_valid(), "totalHours": -1})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in result.shacl_violations] == ["edu:totalHours"]


async def test_malformed_last_modified_is_invalid() -> None:
    result = await _validate({**_valid(), "lastModified": "2026.09.24"})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in result.shacl_violations] == ["edu:lastModified"]


async def test_auto_detection_picks_course_description() -> None:
    multi = await validate_multi(
        _aggregator(), _loader(), _valid(), _loader().profiles(kind="record"), "best-match", None
    )
    assert multi.best_match is not None
    assert multi.best_match.domain_profile == PROFILE
    assert multi.best_match.overall_status is OverallStatus.VALID


async def test_existing_seed_samples_keep_their_expected_verdict() -> None:
    # Mirrors main.validate_by_id without a profile: extract_sample, then best-match over the
    # record profiles. The stub does not need to run: the seed files are read from disk.
    seed = json.loads((SEED_DIR / "seed.json").read_text(encoding="utf-8"))
    expected = json.loads((SEED_DIR / "expected.json").read_text(encoding="utf-8"))
    expected_resources = expected["dataResources"]
    resources = {r["_id"]: r for r in seed["dataresources"]}
    assert set(expected_resources) <= set(resources)
    loader = _loader()
    for rid, exp in expected_resources.items():
        sample = extract_sample(resources[rid])
        if sample is None:
            assert exp["status"] == "NO_SAMPLE", rid
            continue
        multi = await validate_multi(
            _aggregator(), loader, sample, loader.profiles(kind="record"), "best-match", rid
        )
        assert multi.best_match is not None
        got = multi.best_match
        assert got.overall_status.value == exp["status"], (rid, got.domain_profile)
        if exp["profile"] != "auto":
            assert got.domain_profile == exp["profile"], rid
