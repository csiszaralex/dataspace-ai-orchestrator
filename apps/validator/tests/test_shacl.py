from typing import Any

from validator.layers.shacl_validation import run_shacl
from validator.layers.structural import to_rdf_graph
from validator.ontology_loader import OntologyLoader

PROFILE = "edu:CourseGradeRecord"


def _validate(payload: dict[str, Any]) -> tuple[bool, list[dict[str, str]]]:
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
