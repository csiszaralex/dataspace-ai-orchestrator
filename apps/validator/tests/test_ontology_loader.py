import pytest

from validator.ontology_loader import OntologyLoader, ProfileEntry

EDU = "https://thesis.example.org/edu#"
PII = "https://thesis.example.org/pii#"


def test_loader_lists_record_profiles_from_registry_file() -> None:
    assert OntologyLoader().profiles(kind="record") == [
        "edu:CourseGradeRecord", "edu:EnrollmentRecord", "pii:PersonalDataRecord",
        "edu:CourseDescription",
    ]


def test_loader_entry_carries_iri_and_coverage() -> None:
    entry = OntologyLoader().entry("pii:PersonalDataRecord")
    assert isinstance(entry, ProfileEntry)
    assert entry.iri == PII + "PersonalDataRecord"
    assert entry.shapes == "pii-shapes.ttl"
    assert entry.covered_namespaces == (PII,)
    assert entry.covered_roots == ()


def test_loader_resolves_profile_to_shape_graph() -> None:
    loader = OntologyLoader()
    for profile, shape in [
        ("edu:CourseGradeRecord", "CourseGradeShape"),
        ("edu:EnrollmentRecord", "EnrollmentShape"),
        ("pii:PersonalDataRecord", "PersonalDataShape"),
    ]:
        assert shape in loader.shapes_for(profile).serialize(format="turtle")


def test_loader_returns_jsonld_context() -> None:
    loader = OntologyLoader()
    assert "courseCode" in loader.context_for("edu:CourseGradeRecord")["@context"]
    assert "legalBasis" in loader.context_for("pii:PersonalDataRecord")["@context"]


def test_loader_iri_for_and_shorten_roundtrip() -> None:
    loader = OntologyLoader()
    assert loader.iri_for("edu:EnrollmentRecord") == EDU + "EnrollmentRecord"
    assert loader.shorten(PII + "subjectId") == "pii:subjectId"
    assert loader.shorten(EDU + "courseCode") == "edu:courseCode"
    assert loader.shorten("http://www.w3.org/ns/shacl#Violation") == "Violation"


def test_loader_comment_for_reads_rdfs_comment() -> None:
    loader = OntologyLoader()
    assert "pszeudonim" in loader.comment_for("pii:PersonalDataRecord")
    assert loader.comment_for("edu:CourseGradeRecord").startswith("Egy hallgató")


def test_loader_unknown_profile_raises() -> None:
    loader = OntologyLoader()
    with pytest.raises(KeyError):
        loader.shapes_for("edu:Unknown")
    with pytest.raises(KeyError):
        loader.entry("edu:Unknown")


def test_registry_kinds_and_filter() -> None:
    loader = OntologyLoader()
    assert loader.entry("edu:CourseGradeRecord").kind == "record"
    assert loader.entry("ds4s:CatalogueEntry").kind == "document"
    assert loader.entry("ds4s:QualityDeclaration").kind == "document"
    assert set(loader.profiles(kind="record")) == {
        "edu:CourseGradeRecord", "edu:EnrollmentRecord", "pii:PersonalDataRecord",
        "edu:CourseDescription"}
    assert "ds4s:CatalogueEntry" in loader.profiles()
    assert "ds4s:CatalogueEntry" not in loader.profiles(kind="record")
    assert loader.prefixes["ds4s"] == "https://thesis.example.org/ds4s#"
