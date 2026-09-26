from pathlib import Path

from rdflib import Graph

from validator.ontology_loader import OntologyLoader
from validator.verify_shapes import check_meta_shacl, verify_profile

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
