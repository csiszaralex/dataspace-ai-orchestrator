from pathlib import Path

from rdflib import Graph

from validator.ontology_loader import OntologyLoader
from validator.verify_shapes import check_meta_shacl, check_satisfiability, verify_profile

BAD = Path(__file__).parent / "fixtures" / "bad_shapes"
PROFILE = "edu:CourseGradeRecord"


def _graph(name: str) -> Graph:
    g = Graph()
    g.parse(BAD / name, format="turtle")
    return g


def test_meta_shacl_passes_for_education_shapes() -> None:
    shapes = OntologyLoader().shapes_for(PROFILE)
    result = check_meta_shacl(shapes)
    assert result.ok is True
    assert result.findings == []


def test_meta_shacl_fails_for_invalid_constraint_value() -> None:
    result = check_meta_shacl(_graph("not_shacl.ttl"))
    assert result.ok is False
    assert any("minCount" in f for f in result.findings)


def test_verify_profile_reports_meta_level() -> None:
    report = verify_profile(PROFILE, OntologyLoader())
    assert report.profile == PROFILE
    assert report.levels[0].name == "meta-shacl"
    assert report.levels[0].ok is True


def test_satisfiability_passes_for_education_shapes() -> None:
    result = check_satisfiability(OntologyLoader().shapes_for(PROFILE))
    assert result.ok is True


def test_satisfiability_detects_all_four_contradictions() -> None:
    result = check_satisfiability(_graph("unsatisfiable.ttl"))
    assert result.ok is False
    joined = "\n".join(result.findings)
    assert "credits" in joined and "minInclusive" in joined
    assert "term" in joined and "minCount" in joined
    assert "courseCode" in joined and "minLength" in joined
    assert "finalGrade" in joined and "datatype" in joined
    assert len(result.findings) == 4


def test_verify_profile_has_satisfiability_level() -> None:
    report = verify_profile(PROFILE, OntologyLoader())
    assert [lv.name for lv in report.levels][:2] == ["meta-shacl", "satisfiability"]
