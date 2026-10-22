import pytest
from rdflib.namespace import RDF

from validator.layers.structural import StructuralError, to_rdf_graph
from validator.ontology_loader import OntologyLoader


@pytest.fixture
def loader() -> OntologyLoader:
    return OntologyLoader()


def test_to_rdf_graph_produces_triples_when_context_provided(loader: OntologyLoader) -> None:
    payload = {
        "@type": "CourseGradeRecord",
        "courseCode": "VIMIAC20",
        "courseName": "Automated Software Engineering",
        "credits": 5,
        "term": "2026/27/1",
        "finalGrade": 5,
    }
    graph, was_inlined = to_rdf_graph(payload, profile="edu:CourseGradeRecord", loader=loader)
    assert len(graph) > 0
    assert was_inlined is True


def test_to_rdf_graph_uses_existing_context_when_present(loader: OntologyLoader) -> None:
    payload = {
        "@context": {"edu": "https://thesis.example.org/edu#",
                     "courseCode": "edu:courseCode"},
        "@type": "https://thesis.example.org/edu#CourseGradeRecord",
        "courseCode": "VIMIAC20",
    }
    graph, was_inlined = to_rdf_graph(payload, profile="edu:CourseGradeRecord", loader=loader)
    assert len(graph) > 0
    assert was_inlined is False


def test_to_rdf_graph_raises_for_unknown_profile(loader: OntologyLoader) -> None:
    with pytest.raises(StructuralError):
        to_rdf_graph({"foo": "bar"}, profile="edu:Unknown", loader=loader)


def test_to_rdf_graph_forces_profile_type_even_when_payload_has_foreign_type(
    loader: OntologyLoader,
) -> None:
    payload = {"@type": "https://example.org/other#Thing", "courseName": "X"}
    graph, _ = to_rdf_graph(payload, profile="edu:CourseGradeRecord", loader=loader)
    types = {str(o) for _, _, o in graph.triples((None, RDF.type, None))}
    assert "https://thesis.example.org/edu#CourseGradeRecord" in types
    assert "https://example.org/other#Thing" not in types


def test_string_context_is_replaced_by_profile_context(valid_course_grade: dict) -> None:  # type: ignore[type-arg]
    payload = {**valid_course_grade, "@context": "https://example.org/remote-context.jsonld"}
    graph, inlined = to_rdf_graph(payload, "edu:CourseGradeRecord", OntologyLoader())
    assert inlined is True
    assert any(str(p).endswith("#courseCode") for _, p, _ in graph)
