"""Layer 2: run pySHACL against an RDF graph and parse violations."""

from typing import Any

from pyshacl import validate
from pyshacl.errors import ReportableRuntimeError
from rdflib import Graph, Namespace
from rdflib.namespace import RDF

from ..ontology_loader import OntologyLoader

SH = Namespace("http://www.w3.org/ns/shacl#")


class ShapesError(RuntimeError):
    """The shapes graph itself is broken (pySHACL meta-validation failed at runtime)."""


def run_shacl(
    data_graph: Graph,
    profile: str,
    loader: OntologyLoader,
) -> tuple[bool, list[dict[str, Any]]]:
    """Run pySHACL.

    ``sh:Warning``/``sh:Info`` súlyú eredmények bekerülnek a listába, de nem rontják a
    ``conforms``-ot (``allow_warnings=True``), ezért konform gráfnál is lehet nem üres lista.

    Returns (conforms, violations). Each violation is a flat dict with ``path``
    (prefixed, e.g. ``edu:courseCode``), ``message``, ``severity`` (local name),
    ``constraint`` (local name of ``sh:sourceConstraintComponent``, e.g.
    ``MinCountConstraintComponent``) and optionally ``value``.
    """
    shapes_graph = loader.shapes_for(profile)
    try:
        conforms, report_graph, _ = validate(
            data_graph, shacl_graph=shapes_graph, inference="none",
            meta_shacl=True, advanced=False, debug=False, allow_warnings=True,
        )
    except ReportableRuntimeError as exc:
        raise ShapesError(str(exc)) from exc
    return conforms, _parse_violations(report_graph, loader)


def _parse_violations(report_graph: Graph, loader: OntologyLoader) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    for result in report_graph.subjects(RDF.type, SH.ValidationResult):
        path = report_graph.value(result, SH.resultPath)
        message = report_graph.value(result, SH.resultMessage)
        severity = report_graph.value(result, SH.resultSeverity)
        component = report_graph.value(result, SH.sourceConstraintComponent)
        value = report_graph.value(result, SH.value)
        violations.append(
            {
                "path": loader.shorten(path),
                "message": str(message) if message is not None else "",
                "severity": loader.shorten(severity) or "Violation",
                "constraint": loader.shorten(component) or None,
                "value": str(value) if value is not None else None,
            }
        )
    return violations
