"""Layer 2: run pySHACL against an RDF graph and parse violations."""

from typing import Any

from pyshacl import validate
from rdflib import Graph, Namespace
from rdflib.namespace import RDF

from ..ontology_loader import OntologyLoader

SH = Namespace("http://www.w3.org/ns/shacl#")


def run_shacl(
    data_graph: Graph,
    profile: str,
    loader: OntologyLoader,
) -> tuple[bool, list[dict[str, Any]]]:
    """Run pySHACL.

    Returns (conforms, violations). Each violation is a flat dict with the
    fields ``path``, ``message``, ``severity`` (last segment of the IRI), and
    optionally ``value``.
    """
    shapes_graph = loader.shapes_for(profile)
    conforms, report_graph, _ = validate(
        data_graph,
        shacl_graph=shapes_graph,
        inference="none",
        meta_shacl=False,
        advanced=False,
        debug=False,
    )
    if conforms:
        return True, []

    return False, _parse_violations(report_graph)


def _parse_violations(report_graph: Graph) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for result in report_graph.subjects(RDF.type, SH.ValidationResult):
        path = report_graph.value(result, SH.resultPath)
        message = report_graph.value(result, SH.resultMessage)
        severity = report_graph.value(result, SH.resultSeverity)
        value = report_graph.value(result, SH.value)
        violations.append(
            {
                "path": _shorten(path),
                "message": str(message) if message is not None else "",
                "severity": _shorten(severity) or "Violation",
                "value": str(value) if value is not None else None,
            }
        )
    return violations


def _shorten(iri: Any) -> str:
    if iri is None:
        return ""
    s = str(iri)
    if "#" in s:
        return "edu:" + s.rsplit("#", 1)[1] if s.startswith("https://thesis.example.org/edu#") \
            else s.rsplit("#", 1)[1]
    if "/" in s:
        return s.rsplit("/", 1)[1]
    return s
