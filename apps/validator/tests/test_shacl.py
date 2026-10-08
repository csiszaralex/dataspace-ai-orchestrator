from typing import Any

from validator.layers.shacl_validation import run_shacl
from validator.layers.structural import to_rdf_graph
from validator.ontology_loader import OntologyLoader

PROFILE = "edu:CourseGradeRecord"


def _validate(payload: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    loader = OntologyLoader()
    graph, _ = to_rdf_graph(payload, profile=PROFILE, loader=loader)
    return run_shacl(graph, profile=PROFILE, loader=loader)


def test_shacl_passes_for_valid_payload(valid_course_grade: dict[str, Any]) -> None:
    conforms, violations = _validate(valid_course_grade)
    assert conforms is True
    assert violations == []


def test_shacl_reports_missing_course_code(missing_course_code: dict[str, Any]) -> None:
    conforms, violations = _validate(missing_course_code)
    assert conforms is False
    paths = [v["path"] for v in violations]
    assert any("courseCode" in p for p in paths)


def test_shacl_reports_violations_for_unrelated_data(
    not_education_data: dict[str, Any],
) -> None:
    conforms, violations = _validate(not_education_data)
    assert conforms is False
    # Should flag multiple missing required properties
    assert len(violations) >= 2


def _validate_as(payload: dict[str, Any], profile: str) -> tuple[bool, list[dict[str, Any]]]:
    loader = OntologyLoader()
    graph, _ = to_rdf_graph(payload, profile=profile, loader=loader)
    return run_shacl(graph, profile=profile, loader=loader)


def test_violations_carry_constraint_component(missing_course_code: dict[str, Any]) -> None:
    _, violations = _validate(missing_course_code)
    hit = next(v for v in violations if "courseCode" in v["path"])
    assert hit["constraint"] == "MinCountConstraintComponent"
    assert hit["path"] == "edu:courseCode"


def test_enrollment_valid_and_missing_term(
    valid_enrollment: dict[str, Any], enrollment_missing_term: dict[str, Any]
) -> None:
    assert _validate_as(valid_enrollment, "edu:EnrollmentRecord") == (True, [])
    conforms, violations = _validate_as(enrollment_missing_term, "edu:EnrollmentRecord")
    assert conforms is False
    by_path = {v["path"]: v for v in violations}
    assert by_path["edu:term"]["constraint"] == "MinCountConstraintComponent"
    assert by_path["edu:status"]["constraint"] == "InConstraintComponent"


def test_personal_data_valid_and_direct_identifiers(
    valid_personal_data: dict[str, Any], personal_data_direct_identifiers: dict[str, Any]
) -> None:
    assert _validate_as(valid_personal_data, "pii:PersonalDataRecord") == (True, [])
    conforms, violations = _validate_as(
        personal_data_direct_identifiers, "pii:PersonalDataRecord"
    )
    assert conforms is False
    constraints = {(v["path"], v["constraint"]) for v in violations}
    assert ("pii:subjectId", "PatternConstraintComponent") in constraints
    assert ("pii:containsDirectIdentifiers", "HasValueConstraintComponent") in constraints
    assert ("pii:legalBasis", "InConstraintComponent") in constraints


def test_course_grade_shape_does_not_fire_on_enrollment_profile(
    valid_enrollment: dict[str, Any],
) -> None:
    # same shapes file, different targetClass -> only the enrollment shape applies
    conforms, _ = _validate_as(valid_enrollment, "edu:EnrollmentRecord")
    assert conforms is True
