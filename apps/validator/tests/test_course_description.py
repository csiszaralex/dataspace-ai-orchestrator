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


async def _detect(record: dict[str, Any]) -> ValidationResult:
    loader = _loader()
    multi = await validate_multi(
        _aggregator(), loader, record, loader.profiles(kind="record"), "best-match", None
    )
    assert multi.best_match is not None
    return multi.best_match


def _without(field: str) -> dict[str, Any]:
    record = _valid()
    del record[field]
    return record


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(_without("department"), id="missing-department"),
        pytest.param(_without("sourceUrl"), id="missing-sourceUrl"),
        pytest.param({**_valid(), "language": "de"}, id="language-de"),
        pytest.param({**_valid(), "lastModified": "2026.09.24"}, id="malformed-lastModified"),
    ],
)
async def test_auto_detection_keeps_a_broken_course_record_a_course_description(
    record: dict[str, Any],
) -> None:
    # A broken course record ties with the grade profile (which always lacks only `term`); the
    # profile whose JSON-LD context maps more of the payload decides, not the registry order.
    best = await _detect(record)
    assert best.domain_profile == PROFILE
    assert best.overall_status is OverallStatus.INVALID_MISSING_REQUIRED


async def test_auto_detection_of_the_grade_and_enrollment_fixtures_is_unchanged() -> None:
    for name, profile in (
        ("valid_course_grade.json", "edu:CourseGradeRecord"),
        ("valid_enrollment.json", "edu:EnrollmentRecord"),
    ):
        record = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        best = await _detect(record)
        assert (best.domain_profile, best.overall_status) == (profile, OverallStatus.VALID), name


async def test_warnings_do_not_count_against_a_profile_in_auto_detection() -> None:
    # without objectives and syllabus there are two warnings; only Violations count in the rank
    record = _valid()
    del record["objectives"]
    del record["syllabus"]
    del record["department"]
    best = await _detect(record)
    assert best.domain_profile == PROFILE


@pytest.mark.parametrize(
    "url", ["http//portal.vik.bme.hu/x", "httpx://portal.vik.bme.hu/x", "https:/portal"]
)
async def test_source_url_needs_an_http_scheme(url: str) -> None:
    result = await _validate({**_valid(), "sourceUrl": url})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in result.shacl_violations] == ["edu:sourceUrl"]


async def test_https_and_http_source_urls_are_valid() -> None:
    for url in ("https://portal.vik.bme.hu/x", "http://portal.vik.bme.hu/x"):
        result = await _validate({**_valid(), "sourceUrl": url})
        assert result.overall_status is OverallStatus.VALID, url


@pytest.mark.parametrize(
    "value", ["2026-09-24T10:00:00", "2026-09-24T10:00:00Z", "2026-9-24", "2026-13-01"]
)
async def test_last_modified_must_be_a_plain_date(value: str) -> None:
    result = await _validate({**_valid(), "lastModified": value})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert {v.path for v in result.shacl_violations} == {"edu:lastModified"}


@pytest.mark.parametrize("field", ["courseCode", "courseName", "department"])
async def test_empty_string_is_rejected(field: str) -> None:
    result = await _validate({**_valid(), field: ""})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in result.shacl_violations] == [f"edu:{field}"]


_SCALAR_DUPLICATES: dict[str, list[Any]] = {
    "courseCode": ["VIMIAC04", "VIMIAC05"],
    "courseName": ["Egyik", "Másik"],
    "language": ["hu", "en"],
    "credits": [4, 5],
    "department": ["MIT", "AUT"],
    "sourceUrl": ["https://a.example/x", "https://b.example/y"],
    "requirementCode": ["2/1/0/v", "2/0/0/f"],
    "objectives": ["Egyik cél.", "Másik cél."],
    "syllabus": ["Egyik tematika.", "Másik tematika."],
    "totalHours": [120, 150],
    "lastModified": ["2026-09-24", "2026-09-25"],
}


@pytest.mark.parametrize("field", sorted(_SCALAR_DUPLICATES))
async def test_scalar_field_takes_one_value(field: str) -> None:
    result = await _validate({**_valid(), field: _SCALAR_DUPLICATES[field]})
    assert result.overall_status is OverallStatus.INVALID_MISSING_REQUIRED
    violations = [v for v in result.shacl_violations if v.severity == "Violation"]
    assert [(v.path, v.constraint) for v in violations] == [
        (f"edu:{field}", "MaxCountConstraintComponent")
    ]
