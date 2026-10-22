from typing import Any

import pytest

from tests.conftest import FakeAi
from validator.aggregator import Aggregator
from validator.models import AiAssessment, OverallStatus
from validator.multi import rank_key, validate_multi
from validator.ontology_loader import OntologyLoader


def _agg(ai: FakeAi | None = None) -> Aggregator:
    return Aggregator(loader=OntologyLoader(), ai=ai)


async def test_best_match_picks_course_grade_for_grade_payload(
    valid_course_grade: dict[str, Any],
) -> None:
    out = await validate_multi(_agg(), OntologyLoader(), valid_course_grade, "all",
                               "best-match", "r1")
    assert out.mode == "best-match" and len(out.results) == 3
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
