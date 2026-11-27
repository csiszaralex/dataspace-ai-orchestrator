import copy
from typing import Any

import pytest
from validator.aggregator import Aggregator
from validator.layers import shacl_validation
from validator.models import ShaclViolation, ValidationResult
from validator.ontology_loader import OntologyLoader

from evalkit import record_mutation
from evalkit.record_mutation import NEUTRAL_OPERATORS, outcome_of, record_mutants
from evalkit.record_sources import valid_seed_records

COURSE_DESCRIPTION = "edu:CourseDescription"


def _result(*, structural: bool = True, conforms: bool = True,
            severities: tuple[str, ...] = ()) -> ValidationResult:
    return ValidationResult(
        resource_id=None, domain_profile="edu:CourseGradeRecord", structurally_valid=structural,
        shacl_conforms=conforms, overall_status="VALID",
        shacl_violations=[ShaclViolation(path="edu:x", message="m", severity=s)
                          for s in severities],
    )


def _course_description() -> dict[str, Any]:
    return {
        "courseCode": "EVAL0001", "courseName": "Kiértékelési minta", "language": "hu",
        "credits": 4, "department": "EVAL", "objectives": "A tárgy célja a minta bemutatása.",
        "syllabus": "1. Bevezetés", "lastModified": "2026-09-24",
        "sourceUrl": "https://example.org/eval/EVAL0001",
    }


def test_outcome_of_reads_warnings_from_the_violation_list() -> None:
    assert outcome_of(_result()) == "conforms"
    assert outcome_of(_result(severities=("Warning", "Warning"))) == "conforms_with_warning"
    assert outcome_of(_result(conforms=False, severities=("Violation",))) == "nonconforming"
    assert outcome_of(_result(structural=False, conforms=False)) == "nonconforming"
    # An Info entry is not a warning: the record conforms.
    assert outcome_of(_result(severities=("Warning", "Info"))) == "conforms"


def test_drop_required_removes_exactly_one_key_and_expects_nonconforming() -> None:
    record = _course_description()
    mutants = [m for m in record_mutants(COURSE_DESCRIPTION, "s", record, OntologyLoader())
               if m.operator == "drop_required"]
    paths = sorted(m.path for m in mutants)
    assert paths == sorted(["edu:courseCode", "edu:courseName", "edu:language", "edu:credits",
                            "edu:department", "edu:sourceUrl"])
    for mutant in mutants:
        dropped = set(record) - set(mutant.record)
        assert len(dropped) == 1 and set(mutant.record) <= set(record)
        assert mutant.record == {k: v for k, v in record.items() if k not in dropped}
        assert mutant.expected == "nonconforming"
        assert mutant.expected_status == "INVALID_MISSING_REQUIRED"


def test_neutral_operators_keep_the_seed_outcome() -> None:
    loader = OntologyLoader()
    full = _course_description()
    without_objectives = {k: v for k, v in full.items() if k != "objectives"}
    for record, outcome in ((full, "conforms"), (without_objectives, "conforms_with_warning")):
        neutral = [m for m in record_mutants(COURSE_DESCRIPTION, "s", record, loader)
                   if m.operator in NEUTRAL_OPERATORS]
        assert {m.operator for m in neutral} == set(NEUTRAL_OPERATORS)
        assert all(m.expected == outcome and m.expected_status == "VALID" for m in neutral)
    reordered = next(m for m in record_mutants(COURSE_DESCRIPTION, "s", full, loader)
                     if m.operator == "reorder_keys")
    assert reordered.record == full and list(reordered.record) != list(full)
    dropped = {m.path for m in record_mutants(COURSE_DESCRIPTION, "s", full, loader)
               if m.operator == "drop_optional"}
    assert dropped == {"edu:lastModified"}  # the only key present without a minCount


def test_drop_warning_level_expects_conforms_with_warning() -> None:
    mutants = [m for m in record_mutants(COURSE_DESCRIPTION, "s", _course_description(),
                                         OntologyLoader())
               if m.operator == "drop_warning_level"]
    assert sorted(m.path for m in mutants) == ["edu:objectives", "edu:syllabus"]
    for mutant in mutants:
        assert mutant.expected == "conforms_with_warning"
        assert mutant.expected_status == "VALID"


def test_mutants_never_change_the_seed_record_in_place() -> None:
    loader = OntologyLoader()
    for seed in valid_seed_records():
        before = copy.deepcopy(seed.record)
        mutants = list(record_mutants(seed.profile, seed.seed_id, seed.record, loader))
        assert seed.record == before, seed.seed_id
        assert all(m.record is not seed.record for m in mutants)
        assert all(m.record != seed.record or m.operator in NEUTRAL_OPERATORS
                   for m in mutants), seed.seed_id


def test_expected_values_do_not_depend_on_the_validator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert not hasattr(record_mutation, "Aggregator")

    def no_validation(*args: object, **kwargs: object) -> None:
        raise AssertionError("the generator must not validate")

    monkeypatch.setattr(Aggregator, "validate", no_validation)
    monkeypatch.setattr(shacl_validation, "validate", no_validation)
    loader = OntologyLoader()
    mutants = [m for seed in valid_seed_records()
               for m in record_mutants(seed.profile, seed.seed_id, seed.record, loader)]
    assert mutants
    assert {m.profile for m in mutants} == set(loader.profiles())


def test_decimal_bounds_get_out_of_range_mutants() -> None:
    # sh:minInclusive 0.0 is an xsd:decimal literal: its bound is a Decimal, not a float.
    record = {"score": 0.7, "status": "VALID", "profile": "edu:CourseDescription",
              "validatedAt": "2026-11-02T08:30:00Z", "validator": "v", "method": "m",
              "sampleSize": 1, "limitations": ["l"], "advisory": True, "confidence": 0.5}
    mutants = {(m.operator, m.path): m.record for m in record_mutants(
        "ds4s:QualityDeclaration", "s", record, OntologyLoader())
        if m.operator in ("below_min", "above_max")}
    assert mutants[("below_min", "ds4s:score")]["score"] == -1.0
    assert mutants[("above_max", "ds4s:score")]["score"] == 2.0
    assert mutants[("below_min", "ds4s:confidence")]["confidence"] == -1.0
    assert mutants[("above_max", "ds4s:confidence")]["confidence"] == 2.0
