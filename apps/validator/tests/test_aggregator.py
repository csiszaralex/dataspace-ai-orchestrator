from typing import Any

from tests.conftest import FakeAi
from validator.aggregator import Aggregator
from validator.models import AiAssessment, OverallStatus
from validator.ontology_loader import OntologyLoader


def _aggregator() -> Aggregator:
    return Aggregator(loader=OntologyLoader())


async def test_valid_payload_yields_valid_status(valid_course_grade: dict[str, Any]) -> None:
    result = await _aggregator().validate(
        data_resource=valid_course_grade,
        profile="edu:CourseGradeRecord",
        resource_id="r1",
    )
    assert result.overall_status == OverallStatus.VALID
    assert result.structurally_valid is True
    assert result.shacl_conforms is True
    assert result.shacl_violations == []
    assert result.ai_assessment is None


async def test_missing_field_yields_invalid_missing_required(
    missing_course_code: dict[str, Any],
) -> None:
    result = await _aggregator().validate(
        data_resource=missing_course_code,
        profile="edu:CourseGradeRecord",
        resource_id="r2",
    )
    assert result.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    assert result.shacl_conforms is False


async def test_unrelated_data_yields_invalid_semantic_mismatch(
    not_education_data: dict[str, Any],
) -> None:
    result = await _aggregator().validate(
        data_resource=not_education_data,
        profile="edu:CourseGradeRecord",
        resource_id="r3",
    )
    # >= 3 distinct required paths missing -> probably not of this domain
    assert result.overall_status == OverallStatus.INVALID_SEMANTIC_MISMATCH


async def test_bad_values_are_missing_required_not_mismatch(
    personal_data_direct_identifiers: dict[str, Any],
) -> None:
    result = await _aggregator().validate(
        data_resource=personal_data_direct_identifiers,
        profile="pii:PersonalDataRecord",
        resource_id="r4",
    )
    assert result.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    assert result.shacl_conforms is False
    assert len(result.shacl_violations) == 3


async def test_unknown_profile_yields_invalid_unknown_profile(
    valid_course_grade: dict[str, Any],
) -> None:
    result = await _aggregator().validate(
        data_resource=valid_course_grade,
        profile="edu:NotARealProfile",
        resource_id="r4",
    )
    assert result.overall_status == OverallStatus.INVALID_UNKNOWN_PROFILE
    assert result.structurally_valid is False


async def test_aggregator_attaches_feedback(missing_course_code: dict[str, Any]) -> None:
    result = await _aggregator().validate(
        data_resource=missing_course_code, profile="edu:CourseGradeRecord", resource_id="r5"
    )
    assert result.feedback is not None
    assert any(i.path == "edu:courseCode" for i in result.feedback.items)
    assert result.shacl_violations[0].constraint == "MinCountConstraintComponent"


async def test_aggregator_feedback_for_unknown_profile(
    valid_course_grade: dict[str, Any],
) -> None:
    result = await _aggregator().validate(
        data_resource=valid_course_grade, profile="edu:NotARealProfile", resource_id="r6"
    )
    assert result.feedback is not None and "edu:NotARealProfile" in result.feedback.summary


async def test_ai_downgrades_valid_to_warning_only_above_threshold(
    valid_course_grade: dict[str, Any], fake_ai: FakeAi,
) -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=fake_ai)
    fake_ai.queue.append((AiAssessment(is_semantic_match=False, confidence=0.9,
                                       rationale="nem jegy", suggestions=["Ellenőrizd."]), None))
    r = await agg.validate(valid_course_grade, "edu:CourseGradeRecord", "r1")
    assert r.overall_status == OverallStatus.VALID_WITH_WARNING
    assert r.shacl_conforms is True and r.feedback is not None
    assert r.feedback.ai_suggestions == ["Ellenőrizd."] and "AI" in r.feedback.summary
    assert fake_ai.calls[0]["comment"].startswith("Egy hallgató")

    fake_ai.queue.append((AiAssessment(is_semantic_match=False, confidence=0.5,
                                       rationale="bizonytalan", suggestions=[]), None))
    r = await agg.validate(valid_course_grade, "edu:CourseGradeRecord", "r1")
    assert r.overall_status == OverallStatus.VALID            # below 0.8 -> no downgrade


async def test_ai_never_overrides_invalid_and_runs_for_suggestions(
    missing_course_code: dict[str, Any], fake_ai: FakeAi,
) -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=fake_ai)
    fake_ai.queue.append((AiAssessment(is_semantic_match=True, confidence=0.99, rationale="jegy",
                                       suggestions=["Add meg a courseCode-ot."]), None))
    r = await agg.validate(missing_course_code, "edu:CourseGradeRecord", "r2")
    assert r.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    assert r.ai_assessment is not None and r.feedback is not None
    assert r.feedback.ai_suggestions == ["Add meg a courseCode-ot."]
    assert fake_ai.calls[0]["violations"][0].path == "edu:courseCode"


async def test_ai_error_keeps_200_shape_and_skips_on_structural_failure(
    valid_course_grade: dict[str, Any], fake_ai: FakeAi,
) -> None:
    agg = Aggregator(loader=OntologyLoader(), ai=fake_ai)
    fake_ai.queue.append((None, "APIStatusError: overloaded"))
    r = await agg.validate(valid_course_grade, "edu:CourseGradeRecord", "r3")
    assert r.overall_status == OverallStatus.VALID and r.ai_assessment is None
    assert r.ai_error == "APIStatusError: overloaded"

    r = await agg.validate(valid_course_grade, "edu:NotARealProfile", "r4")
    assert r.overall_status == OverallStatus.INVALID_UNKNOWN_PROFILE
    assert len(fake_ai.calls) == 1                           # no AI call on structural failure
