import pytest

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
