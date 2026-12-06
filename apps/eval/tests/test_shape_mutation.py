import pytest
from rdflib import Graph
from rdflib.compare import isomorphic
from validator.ontology_loader import OntologyLoader
from validator.verify_shapes import check_alignment, check_meta_shacl, check_satisfiability

from evalkit.shape_mutation import OPERATORS, shape_mutants

SMALL = """
@prefix sh:  <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex:  <https://example.org/t#> .

ex:ThingShape a sh:NodeShape ;
    sh:targetClass ex:Thing ;
    sh:property [ sh:path ex:count ; sh:minCount 1 ; sh:maxCount 2 ; sh:datatype xsd:integer ;
                  sh:minInclusive 1 ; sh:maxInclusive 30 ] ;
    sh:property [ sh:path ex:kind ; sh:datatype xsd:string ; sh:in ( "a" "b" ) ] .
"""


def _small() -> Graph:
    graph = Graph()
    graph.parse(data=SMALL, format="turtle")
    return graph


def _every_profile_shapes() -> list[tuple[str, str]]:
    loader = OntologyLoader()
    seen: dict[str, str] = {}
    for profile in loader.profiles():
        seen.setdefault(loader.entry(profile).shapes, profile)
    return sorted(seen.items())


@pytest.mark.parametrize(("shapes_file", "profile"), _every_profile_shapes())
def test_unmutated_shapes_pass_every_level(shapes_file: str, profile: str) -> None:
    loader = OntologyLoader()
    shapes = loader.shapes_for(profile)
    entry = loader.entry(profile)
    results = [
        check_meta_shacl(shapes),
        check_satisfiability(shapes),
        check_alignment(shapes, loader.ontology(), entry.covered_roots,
                        entry.covered_namespaces),
    ]
    assert [(r.name, r.ok, r.findings) for r in results] == [
        ("meta-shacl", True, []), ("satisfiability", True, []), ("alignment", True, []),
    ], shapes_file


def test_every_mutant_differs_from_the_original_by_its_operator() -> None:
    original = _small()
    before = Graph()
    for triple in original:
        before.add(triple)
    mutants = list(shape_mutants(original, "small.ttl"))
    assert mutants
    for mutant in mutants:
        assert not isomorphic(mutant.graph, original), (mutant.operator, mutant.site)
        assert mutant.graph is not original
    assert isomorphic(original, before)  # the original graph is never modified


def test_each_in_scope_operator_yields_at_least_one_mutant_per_file_where_it_applies() -> None:
    produced = {m.operator for m in shape_mutants(_small(), "small.ttl")}
    assert produced == {op.name for op in OPERATORS}


def test_an_operator_yields_nothing_where_it_does_not_apply() -> None:
    bare = Graph()
    bare.parse(data="""
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix ex: <https://example.org/t#> .
        ex:S a sh:NodeShape ; sh:property [ sh:path ex:p ] .
    """, format="turtle")
    produced = {m.operator for m in shape_mutants(bare, "bare.ttl")}
    assert produced == {"unknown_path", "path_is_literal"}


def test_sites_are_readable_and_the_order_is_deterministic() -> None:
    first = [(m.operator, m.site) for m in shape_mutants(_small(), "small.ttl")]
    second = [(m.operator, m.site) for m in shape_mutants(_small(), "small.ttl")]
    assert first == second
    assert ("unknown_path", "ThingShape/count") in first
    assert ("unknown_target_class", "ThingShape->Thing") in first


def test_expected_level_comes_from_the_operator() -> None:
    expected = {op.name: (op.level, op.in_scope) for op in OPERATORS}
    assert expected["min_over_max_count"] == ("satisfiability", True)
    assert expected["unknown_path"] == ("alignment", True)
    assert expected["empty_in_list"] == ("satisfiability", False)
    assert expected["pattern_never_matches_enum"] == ("satisfiability", False)
    for mutant in shape_mutants(_small(), "small.ttl"):
        assert (mutant.level, mutant.in_scope) == expected[mutant.operator]
