from validator.ontology_loader import OntologyLoader


def test_loader_returns_known_profiles() -> None:
    loader = OntologyLoader()
    profiles = loader.profiles()
    assert "edu:CourseGradeRecord" in profiles


def test_loader_resolves_profile_to_shape_graph() -> None:
    loader = OntologyLoader()
    shapes = loader.shapes_for("edu:CourseGradeRecord")
    serialized = shapes.serialize(format="turtle")
    assert "CourseGradeShape" in serialized


def test_loader_returns_jsonld_context() -> None:
    loader = OntologyLoader()
    ctx = loader.context_for("edu:CourseGradeRecord")
    assert "courseCode" in ctx["@context"]


def test_loader_unknown_profile_raises() -> None:
    loader = OntologyLoader()
    import pytest

    with pytest.raises(KeyError):
        loader.shapes_for("edu:Unknown")
