from pathlib import Path

from rdflib import Graph

from validator.ontology_loader import OntologyLoader
from validator.verify_shapes import (
    check_alignment,
    check_meta_shacl,
    check_satisfiability,
    verify_profile,
)

BAD = Path(__file__).parent / "fixtures" / "bad_shapes"
PROFILE = "edu:CourseGradeRecord"
EDU = "https://thesis.example.org/edu#"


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


def test_ontology_loader_exposes_union_ontology() -> None:
    ont = OntologyLoader().ontology()
    assert (None, None, None) in ont
    assert any(str(s) == EDU + "CourseGradeRecord" for s in ont.subjects())


def test_alignment_passes_for_education_shapes() -> None:
    loader = OntologyLoader()
    result = check_alignment(
        loader.shapes_for(PROFILE), loader.ontology(), covered_roots=(EDU + "LearningResource",)
    )
    assert result.ok is True, result.findings


def test_alignment_reports_dangling_iris() -> None:
    loader = OntologyLoader()
    result = check_alignment(_graph("dangling.ttl"), loader.ontology(), covered_roots=())
    assert result.ok is False
    joined = "\n".join(result.findings)
    assert "NoSuchRecord" in joined and "noSuchProperty" in joined


def test_alignment_reports_uncovered_class() -> None:
    loader = OntologyLoader()
    empty_shapes = Graph()
    result = check_alignment(
        empty_shapes, loader.ontology(), covered_roots=(EDU + "LearningResource",)
    )
    assert result.ok is False
    assert any("CourseGradeRecord" in f and "no shape" in f for f in result.findings)


def test_verify_profile_has_three_levels_all_ok() -> None:
    report = verify_profile(PROFILE, OntologyLoader())
    assert [lv.name for lv in report.levels] == ["meta-shacl", "satisfiability", "alignment"]
    assert report.ok is True, report.to_dict()


PII = "https://thesis.example.org/pii#"


def test_satisfiability_flags_equal_exclusive_bounds_and_groups_paths_by_full_iri() -> None:
    result = check_satisfiability(_graph("exclusive_equal.ttl"))
    assert result.ok is False
    joined = "\n".join(result.findings)
    assert "credits" in joined and "minExclusive" in joined
    assert "datatype" not in joined, result.findings   # edu:status vs pii:status are distinct paths
    assert len(result.findings) == 1


def test_alignment_covers_namespace() -> None:
    loader = OntologyLoader()
    ok = check_alignment(
        loader.shapes_for("pii:PersonalDataRecord"), loader.ontology(),
        covered_roots=(), covered_namespaces=(PII,),
    )
    assert ok.ok is True, ok.findings
    missing = check_alignment(
        Graph(), loader.ontology(), covered_roots=(), covered_namespaces=(PII,)
    )
    assert any("PersonalDataRecord" in f and "no shape" in f for f in missing.findings)


def test_verify_profile_uses_registry_coverage_for_every_profile() -> None:
    loader = OntologyLoader()
    for profile in loader.profiles():
        report = verify_profile(profile, loader)
        assert report.ok is True, (profile, report.to_dict())


_PREFIXES = """
@prefix sh:  <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix edu: <https://thesis.example.org/edu#> .
"""


def _inline(*property_bodies: str) -> Graph:
    """Shapes graph with one node shape; each body is the inside of one ``sh:property [ ... ]``.

    Inline Turtle keeps the single constraint under test next to its assertion; the two
    fixtures in ``bad_shapes/`` are used where a file reads better than a string.
    """
    props = " ;\n".join(f"sh:property [ {body} ]" for body in property_bodies)
    ttl = f"{_PREFIXES}\nedu:S a sh:NodeShape ; sh:targetClass edu:R ;\n{props} .\n"
    g = Graph()
    g.parse(data=ttl, format="turtle")
    return g


def test_satisfiability_flags_an_empty_enumeration() -> None:
    result = check_satisfiability(_graph("empty_in.ttl"))
    assert result.ok is False
    assert len(result.findings) == 1
    assert "status" in result.findings[0] and "sh:in" in result.findings[0]


def test_satisfiability_flags_an_enumeration_no_member_of_which_matches_the_pattern() -> None:
    result = check_satisfiability(_graph("enum_pattern.ttl"))
    assert result.ok is False
    assert len(result.findings) == 1
    assert "status" in result.findings[0] and "pattern" in result.findings[0]


def test_satisfiability_accepts_an_enumeration_with_one_admissible_member() -> None:
    result = check_satisfiability(
        _inline('sh:path edu:status ; sh:in ( "active" "42" ) ; sh:pattern "^[0-9]+$"')
    )
    assert result.ok is True, result.findings
    assert result.findings == []


def test_satisfiability_flags_an_enumeration_of_the_wrong_datatype() -> None:
    bad = check_satisfiability(
        _inline('sh:path edu:code ; sh:in ( "a" "b" ) ; sh:datatype xsd:integer')
    )
    assert len(bad.findings) == 1
    assert "code" in bad.findings[0] and "datatype" in bad.findings[0]
    good = check_satisfiability(
        _inline('sh:path edu:code ; sh:in ( "a" "b" ) ; sh:datatype xsd:string')
    )
    assert good.findings == []


def test_satisfiability_flags_an_enumeration_outside_the_length_and_range_bounds() -> None:
    result = check_satisfiability(
        _inline(
            'sh:path edu:code ; sh:in ( "abc" ) ; sh:minLength 5',
            "sh:path edu:credits ; sh:in ( 1 2 ) ; sh:minInclusive 3",
        )
    )
    assert len(result.findings) == 2
    joined = "\n".join(result.findings)
    assert "code" in joined and "minLength" in joined
    assert "credits" in joined and "minInclusive" in joined


def test_satisfiability_respects_pattern_flags() -> None:
    with_flags = check_satisfiability(
        _inline('sh:path edu:s ; sh:in ( "ACTIVE" ) ; sh:pattern "^active$" ; sh:flags "i"')
    )
    assert with_flags.findings == []
    without = check_satisfiability(
        _inline('sh:path edu:s ; sh:in ( "ACTIVE" ) ; sh:pattern "^active$"')
    )
    assert len(without.findings) == 1


def test_satisfiability_reports_an_invalid_pattern() -> None:
    result = check_satisfiability(_inline('sh:path edu:s ; sh:in ( "a" ) ; sh:pattern "("'))
    assert result.findings == ["s: invalid sh:pattern"]


def test_satisfiability_ignores_a_malformed_enumeration_list() -> None:
    g = _inline("sh:path edu:s ; sh:in [ sh:minCount 1 ]")
    assert check_satisfiability(g).findings == []


def test_satisfiability_passes_for_every_registered_profile() -> None:
    loader = OntologyLoader()
    for profile in loader.profiles():
        result = check_satisfiability(loader.shapes_for(profile))
        assert result.ok is True, (profile, result.findings)
        assert result.findings == []
