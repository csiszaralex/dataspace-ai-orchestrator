from validator.feedback import build_feedback, no_sample_feedback
from validator.models import OverallStatus, ShaclViolation

PROFILE = "edu:CourseGradeRecord"


def _v(path: str, constraint: str, message: str = "m", value: str | None = None) -> ShaclViolation:
    return ShaclViolation(path=path, message=message, severity="Violation",
                          constraint=constraint, value=value)


def test_valid_feedback_has_summary_and_no_items() -> None:
    fb = build_feedback(PROFILE, OverallStatus.VALID, [])
    assert fb.items == [] and fb.ai_suggestions == []
    assert "megfelel" in fb.summary.lower() and PROFILE in fb.summary


def test_templates_cover_min_count_range_datatype_in_pattern_has_value() -> None:
    violations = [
        _v("edu:courseCode", "MinCountConstraintComponent"),
        _v("edu:credits", "MaxInclusiveConstraintComponent", value="40"),
        _v("edu:finalGrade", "DatatypeConstraintComponent", value="five"),
        _v("edu:status", "InConstraintComponent", value="graduated"),
        _v("pii:subjectId", "PatternConstraintComponent", value="anna@x"),
        _v("pii:containsDirectIdentifiers", "HasValueConstraintComponent", value="true"),
    ]
    fb = build_feedback(PROFILE, OverallStatus.INVALID_MISSING_REQUIRED, violations)
    by_path = {i.path: i for i in fb.items}
    assert "hiányzik" in by_path["edu:courseCode"].problem.lower()
    assert "edu:courseCode" in by_path["edu:courseCode"].how_to_fix
    credits_problem = by_path["edu:credits"].problem
    assert "40" in credits_problem and "tartomány" in credits_problem.lower()
    assert "típus" in by_path["edu:finalGrade"].problem.lower()
    status_item = by_path["edu:status"]
    assert "graduated" in status_item.problem and "megengedett" in status_item.how_to_fix.lower()
    assert "minta" in by_path["pii:subjectId"].problem.lower()
    assert "true" in by_path["pii:containsDirectIdentifiers"].problem
    assert fb.summary.startswith("6 probléma")


def test_unknown_constraint_falls_back_to_shacl_message() -> None:
    fb = build_feedback(PROFILE, OverallStatus.INVALID_MISSING_REQUIRED,
                        [_v("edu:x", "NodeKindConstraintComponent", message="Egyedi üzenet.")])
    assert fb.items[0].problem == "Egyedi üzenet."
    assert fb.items[0].how_to_fix


def test_ai_suggestions_are_appended_and_warning_summary_mentions_ai() -> None:
    fb = build_feedback(
        PROFILE, OverallStatus.VALID_WITH_WARNING, [], ai_suggestions=("Nevezd át.",)
    )
    assert fb.ai_suggestions == ["Nevezd át."]
    assert "AI" in fb.summary


def test_no_sample_feedback_names_the_catalog_field() -> None:
    fb = no_sample_feedback("res-1")
    assert "anonymized_extract" in fb.summary and "res-1" in fb.summary
    assert fb.items[0].path == "anonymized_extract"
