"""Formal verification of the validator's own artefacts (SHACL shapes + ontology).

Three deterministic levels:
1. meta-SHACL   -- the shapes graph conforms to the SHACL-of-SHACL meta shapes
2. satisfiability -- no property shape carries contradictory constraints
3. alignment + coverage -- every targetClass/path exists in the ontology, and every
   relevant ontology class has a shape
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field

from pyshacl.entrypoints import meta_validate
from rdflib import Graph, Namespace
from rdflib.namespace import OWL, RDF, RDFS
from rdflib.term import Literal

from .ontology_loader import OntologyLoader

SH = Namespace("http://www.w3.org/ns/shacl#")

COVERED_ROOTS: dict[str, tuple[str, ...]] = {
    "edu:CourseGradeRecord": ("https://thesis.example.org/edu#LearningResource",),
}


@dataclass
class LevelResult:
    name: str
    ok: bool
    findings: list[str] = field(default_factory=list)


@dataclass
class VerificationReport:
    profile: str
    levels: list[LevelResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(level.ok for level in self.levels)

    def to_dict(self) -> dict:
        return {
            "profile": self.profile,
            "ok": self.ok,
            "levels": [
                {"name": lv.name, "ok": lv.ok, "findings": lv.findings} for lv in self.levels
            ],
        }


def check_meta_shacl(shapes: Graph) -> LevelResult:
    """Level 1: validate the shapes graph against the SHACL meta-shapes.

    Note: the installed pySHACL (0.31.x) raises ``ReportableRuntimeError`` from
    ``pyshacl.validate(..., shacl_graph=None, meta_shacl=True)`` whenever the
    meta-validation itself fails, instead of returning a non-conforming report.
    That makes it impossible to recover per-violation findings for a broken
    shapes graph. We instead call pySHACL's internal ``meta_validate`` helper
    directly -- the same routine ``validate(meta_shacl=True)`` delegates to --
    which loads the bundled SHACL-SHACL meta-shapes graph and runs a normal
    ``validate()`` with it as ``shacl_graph=``, returning an ordinary
    ``(conforms, report_graph, report_text)`` tuple in both the pass and fail
    case so violations can be parsed the same way as layer 2's SHACL run.
    """
    conforms, report_graph, _ = meta_validate(shapes, inference="none", advanced=False)
    findings: list[str] = []
    if not conforms:
        for result in report_graph.subjects(RDF.type, SH.ValidationResult):
            path = report_graph.value(result, SH.resultPath)
            message = report_graph.value(result, SH.resultMessage)
            findings.append(f"{_local(path)}: {message}")
    return LevelResult(name="meta-shacl", ok=conforms and not findings, findings=findings)


def check_satisfiability(shapes: Graph) -> LevelResult:
    """Level 2: no property shape may carry constraints that no value can satisfy."""
    findings: list[str] = []
    for node_shape in shapes.subjects(RDF.type, SH.NodeShape):
        by_path: dict[str, list[object]] = {}
        for pshape in shapes.objects(node_shape, SH.property):
            path = _local(shapes.value(pshape, SH.path))
            by_path.setdefault(path, []).append(pshape)
            _check_range(shapes, pshape, path, SH.minInclusive, SH.maxInclusive, findings)
            _check_range(shapes, pshape, path, SH.minExclusive, SH.maxExclusive, findings)
            _check_range(shapes, pshape, path, SH.minCount, SH.maxCount, findings)
            _check_range(shapes, pshape, path, SH.minLength, SH.maxLength, findings)
        for path, pshapes in by_path.items():
            datatypes = {shapes.value(p, SH.datatype) for p in pshapes}
            datatypes.discard(None)
            if len(datatypes) > 1:
                names = ", ".join(sorted(_local(d) for d in datatypes))
                findings.append(f"{path}: conflicting datatype constraints ({names})")
    return LevelResult(name="satisfiability", ok=not findings, findings=findings)


def _check_range(
    shapes: Graph, pshape: object, path: str, lo_pred, hi_pred, findings: list[str]
) -> None:
    lo = shapes.value(pshape, lo_pred)
    hi = shapes.value(pshape, hi_pred)
    if isinstance(lo, Literal) and isinstance(hi, Literal):
        try:
            if lo.toPython() > hi.toPython():
                findings.append(
                    f"{path}: {_local(lo_pred)} {lo} > {_local(hi_pred)} {hi} (unsatisfiable)"
                )
        except TypeError:
            findings.append(f"{path}: non-comparable {_local(lo_pred)}/{_local(hi_pred)}")


def check_alignment(
    shapes: Graph, ontology: Graph, covered_roots: tuple[str, ...]
) -> LevelResult:
    """Level 3: every targetClass/path IRI exists in the ontology; every class under a
    covered root has a NodeShape targeting it."""
    findings: list[str] = []
    classes = set(ontology.subjects(RDF.type, OWL.Class)) | set(
        ontology.subjects(RDF.type, RDFS.Class)
    )
    properties = (
        set(ontology.subjects(RDF.type, OWL.DatatypeProperty))
        | set(ontology.subjects(RDF.type, OWL.ObjectProperty))
        | set(ontology.subjects(RDF.type, RDF.Property))
    )
    targeted: set[object] = set()
    for node_shape in shapes.subjects(RDF.type, SH.NodeShape):
        for target in shapes.objects(node_shape, SH.targetClass):
            targeted.add(target)
            if target not in classes:
                findings.append(f"{_local(target)}: targetClass not in ontology")
        for pshape in shapes.objects(node_shape, SH.property):
            path = shapes.value(pshape, SH.path)
            if path is not None and path not in properties:
                findings.append(f"{_local(path)}: path not in ontology")

    for root in covered_roots:
        root_ref = next((c for c in classes if str(c) == root), None)
        if root_ref is None:
            findings.append(f"{_local(root)}: covered root missing from ontology")
            continue
        for cls in _subclasses(ontology, root_ref):
            if cls not in targeted:
                findings.append(f"{_local(cls)}: no shape targets this class")
    return LevelResult(name="alignment", ok=not findings, findings=findings)


def _subclasses(ontology: Graph, root: object) -> set[object]:
    found: set[object] = set()
    frontier = [root]
    while frontier:
        current = frontier.pop()
        for sub in ontology.subjects(RDFS.subClassOf, current):
            if sub not in found:
                found.add(sub)
                frontier.append(sub)
    return found


def verify_profile(profile: str, loader: OntologyLoader) -> VerificationReport:
    shapes = loader.shapes_for(profile)
    report = VerificationReport(profile=profile)
    report.levels.append(check_meta_shacl(shapes))
    report.levels.append(check_satisfiability(shapes))
    report.levels.append(
        check_alignment(shapes, loader.ontology(), COVERED_ROOTS.get(profile, ()))
    )
    return report


def _local(iri: object) -> str:
    if iri is None:
        return ""
    s = str(iri)
    return s.rsplit("#", 1)[-1] if "#" in s else s.rsplit("/", 1)[-1]


def main() -> int:
    """CLI: verify every registered profile, print a JSON report, exit 1 on failure."""
    loader = OntologyLoader()
    reports = [verify_profile(p, loader) for p in loader.profiles()]
    print(json.dumps([r.to_dict() for r in reports], ensure_ascii=False, indent=2))
    return 0 if all(r.ok for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
