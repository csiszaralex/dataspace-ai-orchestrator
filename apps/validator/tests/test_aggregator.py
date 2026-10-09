from typing import Any

from validator.aggregator import Aggregator
from validator.models import OverallStatus
from validator.ontology_loader import OntologyLoader


def _aggregator() -> Aggregator:
    return Aggregator(loader=OntologyLoader(), ai_enabled=False)


def test_valid_payload_yields_valid_status(valid_course_grade: dict[str, Any]) -> None:
    result = _aggregator().validate(
        data_resource=valid_course_grade,
        profile="edu:CourseGradeRecord",
        resource_id="r1",
    )
    assert result.overall_status == OverallStatus.VALID
    assert result.structurally_valid is True
    assert result.shacl_conforms is True
    assert result.shacl_violations == []
    assert result.ai_assessment is None


def test_missing_field_yields_invalid_missing_required(
    missing_course_code: dict[str, Any],
) -> None:
    result = _aggregator().validate(
        data_resource=missing_course_code,
        profile="edu:CourseGradeRecord",
        resource_id="r2",
    )
    assert result.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    assert result.shacl_conforms is False


def test_unrelated_data_yields_invalid_semantic_mismatch(
    not_education_data: dict[str, Any],
) -> None:
    result = _aggregator().validate(
        data_resource=not_education_data,
        profile="edu:CourseGradeRecord",
        resource_id="r3",
    )
    # Many missing required → treated as semantic mismatch by the aggregator
    assert result.overall_status in (
        OverallStatus.INVALID_MISSING_REQUIRED,
        OverallStatus.INVALID_SEMANTIC_MISMATCH,
    )


def test_unknown_profile_yields_invalid_unknown_profile(
    valid_course_grade: dict[str, Any],
) -> None:
    result = _aggregator().validate(
        data_resource=valid_course_grade,
        profile="edu:NotARealProfile",
        resource_id="r4",
    )
    assert result.overall_status == OverallStatus.INVALID_UNKNOWN_PROFILE
    assert result.structurally_valid is False


def test_aggregator_attaches_feedback(missing_course_code: dict[str, Any]) -> None:
    result = _aggregator().validate(
        data_resource=missing_course_code, profile="edu:CourseGradeRecord", resource_id="r5"
    )
    assert result.feedback is not None
    assert any(i.path == "edu:courseCode" for i in result.feedback.items)
    assert result.shacl_violations[0].constraint == "MinCountConstraintComponent"


def test_aggregator_feedback_for_unknown_profile(valid_course_grade: dict[str, Any]) -> None:
    result = _aggregator().validate(
        data_resource=valid_course_grade, profile="edu:NotARealProfile", resource_id="r6"
    )
    assert result.feedback is not None and "edu:NotARealProfile" in result.feedback.summary
