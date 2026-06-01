from validator.models import (
    AiAssessment,
    OverallStatus,
    ShaclViolation,
    ValidationRequest,
    ValidationResult,
)


def test_validation_request_requires_domain_profile() -> None:
    req = ValidationRequest(
        data_resource={"foo": "bar"}, domain_profile="edu:CourseGradeRecord"
    )
    assert req.domain_profile == "edu:CourseGradeRecord"


def test_validation_result_aggregate_shape() -> None:
    result = ValidationResult(
        resource_id="r1",
        domain_profile="edu:CourseGradeRecord",
        structurally_valid=True,
        shacl_conforms=False,
        shacl_violations=[
            ShaclViolation(
                path="edu:courseCode",
                message="Missing courseCode",
                severity="Violation",
            )
        ],
        ai_assessment=None,
        overall_status=OverallStatus.INVALID_MISSING_REQUIRED,
    )
    dumped = result.model_dump()
    assert dumped["shaclViolations"][0]["path"] == "edu:courseCode"
    assert dumped["overallStatus"] == "INVALID_MISSING_REQUIRED"


def test_ai_assessment_optional() -> None:
    ai = AiAssessment(
        is_semantic_match=True,
        confidence=0.82,
        rationale="ok",
        suggestions=["add courseCode"],
    )
    assert 0.0 <= ai.confidence <= 1.0
