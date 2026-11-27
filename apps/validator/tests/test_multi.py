from typing import Any

import pytest

from tests.conftest import FakeAi
from validator.aggregator import Aggregator
from validator.models import AiAssessment, OverallStatus, ShaclViolation, ValidationResult
from validator.multi import rank_key, validate_multi
from validator.ontology_loader import OntologyLoader


def _result(*violations: ShaclViolation) -> ValidationResult:
    return ValidationResult(
        resource_id=None, domain_profile="edu:CourseGradeRecord", structurally_valid=True,
        shacl_conforms=False, shacl_violations=list(violations),
        overall_status=OverallStatus.INVALID_MISSING_REQUIRED)


def _v(path: str, severity: str = "Violation",
       constraint: str = "DatatypeConstraintComponent") -> ShaclViolation:
    return ShaclViolation(path=path, message="", severity=severity, constraint=constraint)


def _agg(ai: FakeAi | None = None) -> Aggregator:
    return Aggregator(loader=OntologyLoader(), ai=ai)


async def test_best_match_picks_course_grade_for_grade_payload(
    valid_course_grade: dict[str, Any],
) -> None:
    out = await validate_multi(_agg(), OntologyLoader(), valid_course_grade, "all",
                               "best-match", "r1")
    assert out.mode == "best-match" and len(out.results) == 4
    assert out.best_match is not None
    assert out.best_match.domain_profile == "edu:CourseGradeRecord"
    assert out.overall_status == OverallStatus.VALID
    # sorted best first
    assert [r.domain_profile for r in out.results][0] == "edu:CourseGradeRecord"


async def test_all_means_record_profiles_and_explicit_documents_are_honoured(
    valid_course_grade: dict[str, Any],
) -> None:
    loader = OntologyLoader()
    out = await validate_multi(_agg(), loader, valid_course_grade, "all", "best-match", "r1")
    assert {r.domain_profile for r in out.results} == set(loader.profiles(kind="record"))
    assert out.best_match is not None
    assert out.best_match.domain_profile == "edu:CourseGradeRecord"
    explicit = await validate_multi(
        _agg(), loader, valid_course_grade, ["edu:CourseGradeRecord", "ds4s:CatalogueEntry"],
        "best-match", "r1")
    assert {r.domain_profile for r in explicit.results} == {
        "edu:CourseGradeRecord", "ds4s:CatalogueEntry"}


async def test_best_match_picks_enrollment_for_enrollment_payload(
    valid_enrollment: dict[str, Any],
) -> None:
    out = await validate_multi(_agg(), OntologyLoader(), valid_enrollment,
                               ["edu:CourseGradeRecord", "edu:EnrollmentRecord"],
                               "best-match", None)
    assert out.best_match is not None and out.best_match.domain_profile == "edu:EnrollmentRecord"


async def test_all_mode_overall_is_worst_status(valid_course_grade: dict[str, Any]) -> None:
    out = await validate_multi(_agg(), OntologyLoader(), valid_course_grade, "all", "all", None)
    assert out.mode == "all" and out.best_match is not None
    assert out.overall_status in (OverallStatus.INVALID_SEMANTIC_MISMATCH,
                                  OverallStatus.INVALID_MISSING_REQUIRED)


async def test_foreign_payload_ranks_fewer_violations_first(
    not_education_data: dict[str, Any],
) -> None:
    out = await validate_multi(_agg(), OntologyLoader(), not_education_data, "all",
                               "best-match", None)
    assert all(r.overall_status.value.startswith("INVALID_") for r in out.results)
    counts = [len(r.shacl_violations) for r in out.results]
    assert counts == sorted(counts)


async def test_unknown_profile_in_list_is_reported_not_raised(
    valid_course_grade: dict[str, Any],
) -> None:
    out = await validate_multi(_agg(), OntologyLoader(), valid_course_grade,
                               ["edu:CourseGradeRecord", "edu:Nope"], "best-match", None)
    statuses = {r.domain_profile: r.overall_status for r in out.results}
    assert statuses["edu:Nope"] == OverallStatus.INVALID_UNKNOWN_PROFILE
    assert out.best_match is not None and out.best_match.domain_profile == "edu:CourseGradeRecord"


async def test_rank_uses_ai_confidence_as_tiebreak(valid_course_grade: dict[str, Any]) -> None:
    ai = FakeAi()
    # same SHACL verdict for both profiles is impossible here, so test rank_key directly
    a = await _agg().validate(valid_course_grade, "edu:CourseGradeRecord", None)
    b = a.model_copy(update={"ai_assessment": AiAssessment(is_semantic_match=True, confidence=0.9,
                                                           rationale="", suggestions=[])})
    assert rank_key(b) < rank_key(a)
    assert ai.calls == []


async def test_empty_profiles_raises(valid_course_grade: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        await validate_multi(_agg(), OntologyLoader(), valid_course_grade, [], "best-match", "r1")


def test_rank_counts_a_path_with_several_violations_once() -> None:
    one_bad_value = _result(_v("edu:credits"), _v("edu:credits"), _v("edu:credits"))
    two_missing = _result(_v("edu:a"), _v("edu:b"))
    assert rank_key(one_bad_value) < rank_key(two_missing)


def test_rank_still_prefers_fewer_violated_paths() -> None:
    assert rank_key(_result(_v("edu:a"))) < rank_key(_result(_v("edu:a"), _v("edu:b")))


def test_rank_ignores_warnings_when_counting_paths() -> None:
    plain = _result(_v("edu:a"))
    with_warnings = _result(_v("edu:a"), _v("edu:b", "Warning"), _v("edu:c", "Warning"))
    assert rank_key(with_warnings) == rank_key(plain)


def test_rank_counts_node_level_violations_without_a_path() -> None:
    node_a = _v("", constraint="ClosedConstraintComponent")
    node_b = _v("", constraint="NodeConstraintComponent")
    assert rank_key(_result(node_a, node_a))[1] == 1
    assert rank_key(_result(node_a, node_b))[1] == 2
    assert rank_key(_result(node_a, _v("edu:a")))[1] == 2


async def test_best_match_keeps_the_profile_of_a_record_with_one_ill_typed_value(
    valid_course_grade: dict[str, Any],
) -> None:
    record = {**valid_course_grade, "credits": "not-a-integer"}
    out = await validate_multi(_agg(), OntologyLoader(), record, "all", "best-match", None)
    assert out.best_match is not None
    assert out.best_match.domain_profile == "edu:CourseGradeRecord"
