"""Formal verification of the validator's own artefacts (SHACL shapes + ontology).

Three deterministic levels:
1. meta-SHACL   -- the shapes graph conforms to the SHACL-of-SHACL meta shapes
2. satisfiability -- no property shape carries contradictory constraints
3. alignment + coverage -- every targetClass/path exists in the ontology, and every
   relevant ontology class has a shape
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field

from pyshacl.entrypoints import meta_validate
from rdflib import Graph, Namespace
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.term import BNode, Literal, Node

from .ontology_loader import OntologyLoader

SH = Namespace("http://www.w3.org/ns/shacl#")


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
    """Level 2: no property shape may carry constraints that no value can satisfy.

    Checks, per property shape: the four minimum/maximum pairs (inclusive, exclusive, count,
    length); conflicting ``sh:datatype`` values on one path of a node shape; and enumerations,
    i.e. an empty ``sh:in``, or an ``sh:in`` none of whose members satisfies the datatype,
    pattern, length and range constraints of the same property shape. This is not a general
    SHACL satisfiability decision: other constraint combinations are not examined.
    """
    findings: list[str] = []
    for node_shape in shapes.subjects(RDF.type, SH.NodeShape):
        by_path: dict[str, list[Node]] = {}  # keyed by FULL path IRI
        for pshape in shapes.objects(node_shape, SH.property):
            path_ref = shapes.value(pshape, SH.path)
            path = _local(path_ref)
            by_path.setdefault(str(path_ref), []).append(pshape)
            _check_range(shapes, pshape, path, SH.minInclusive, SH.maxInclusive, findings)
            _check_range(shapes, pshape, path, SH.minExclusive, SH.maxExclusive, findings,
                         strict=True)
            _check_range(shapes, pshape, path, SH.minCount, SH.maxCount, findings)
            _check_range(shapes, pshape, path, SH.minLength, SH.maxLength, findings)
            _check_enumeration(shapes, pshape, path, findings)
        for path_iri, pshapes in by_path.items():
            datatypes = {str(shapes.value(p, SH.datatype)) for p in pshapes
                         if shapes.value(p, SH.datatype) is not None}
            if len(datatypes) > 1:
                names = ", ".join(sorted(_local(d) for d in datatypes))
                findings.append(f"{_local(path_iri)}: conflicting datatype constraints ({names})")
    return LevelResult(name="satisfiability", ok=not findings, findings=findings)


def _check_range(
    shapes: Graph, pshape: Node, path: str, lo_pred: Node, hi_pred: Node, findings: list[str],
    *, strict: bool = False,
) -> None:
    """``strict`` = exclusive bounds: minExclusive == maxExclusive leaves no admissible value."""
    lo = shapes.value(pshape, lo_pred)
    hi = shapes.value(pshape, hi_pred)
    if isinstance(lo, Literal) and isinstance(hi, Literal):
        try:
            lo_v, hi_v = lo.toPython(), hi.toPython()
            bad = lo_v >= hi_v if strict else lo_v > hi_v
            if bad:
                op = ">=" if strict else ">"
                findings.append(
                    f"{path}: {_local(lo_pred)} {lo} {op} {_local(hi_pred)} {hi} (unsatisfiable)"
                )
        except TypeError:
            findings.append(f"{path}: non-comparable {_local(lo_pred)}/{_local(hi_pred)}")


_MEMBER_CONSTRAINTS = (
    SH.datatype, SH.pattern, SH.minLength, SH.maxLength,
    SH.minInclusive, SH.maxInclusive, SH.minExclusive, SH.maxExclusive,
)


def _enumeration(shapes: Graph, head: Node) -> list[Node] | None:
    """Members of the RDF list at ``head``, or None if it is not a well-formed list."""
    members: list[Node] = []
    seen: set[Node] = set()
    node = head
    while node != RDF.nil:
        if node in seen or isinstance(node, Literal):
            return None
        seen.add(node)
        firsts = list(shapes.objects(node, RDF.first))
        rests = list(shapes.objects(node, RDF.rest))
        if len(firsts) != 1 or len(rests) != 1:
            return None
        members.append(firsts[0])
        node = rests[0]
    return members


def _string_form(member: Node) -> str | None:
    """The string ``sh:pattern`` and length constraints apply to, or None for a blank node.

    Same string form as ``value_node_to_string`` in
    ``pyshacl.constraints.core.string_based_constraints``; pySHACL's pattern component also
    rejects blank nodes outright, which the None expresses."""
    if isinstance(member, BNode):
        return None
    if isinstance(member, Literal) and member.value is not None and (
        member.datatype in (None, RDF.langString, XSD.string)
    ):
        return str(member.value)
    return str(member)


def _compile_pattern(pattern: Literal, flags: Node | None) -> re.Pattern[str] | None:
    """Compile like ``PatternConstraintComponent``: only the flags ``i`` and ``m`` are honoured.
    None if the pattern does not compile."""
    re_flags = 0
    if isinstance(flags, Literal):
        letters = str(flags).lower()
        re_flags |= re.I if "i" in letters else 0
        re_flags |= re.M if "m" in letters else 0
    try:
        return re.compile(str(pattern), re_flags)
    except re.error:
        return None


def _admissible(
    shapes: Graph, pshape: Node, member: Node, matcher: re.Pattern[str] | None,
) -> bool:
    """True if ``member`` satisfies every enumeration-relevant constraint of ``pshape``."""
    datatype = shapes.value(pshape, SH.datatype)
    if datatype is not None:
        if not isinstance(member, Literal):
            return False
        actual = member.datatype or (RDF.langString if member.language else XSD.string)
        if actual != datatype:
            return False
    text = _string_form(member)
    if matcher is not None and (text is None or matcher.search(text) is None):
        return False
    for pred, ok in (
        (SH.minLength, lambda n, t: len(t) >= n), (SH.maxLength, lambda n, t: len(t) <= n),
    ):
        bound = shapes.value(pshape, pred)
        if isinstance(bound, Literal) and isinstance(bound.toPython(), int):
            if text is None or not ok(bound.toPython(), text):
                return False
    for pred, ok in (
        (SH.minInclusive, lambda v, b: v >= b), (SH.maxInclusive, lambda v, b: v <= b),
        (SH.minExclusive, lambda v, b: v > b), (SH.maxExclusive, lambda v, b: v < b),
    ):
        bound = shapes.value(pshape, pred)
        if isinstance(bound, Literal):
            if not isinstance(member, Literal):
                return False
            try:
                if not ok(member.toPython(), bound.toPython()):
                    return False
            except TypeError:
                return False
    return True


def _check_enumeration(shapes: Graph, pshape: Node, path: str, findings: list[str]) -> None:
    """An ``sh:in`` list is a finite value space: it is empty, or no member passes the other
    value constraints of the same property shape. A malformed list is meta-SHACL's business."""
    head = shapes.value(pshape, SH["in"])
    if head is None:
        return
    members = _enumeration(shapes, head)
    if members is None:
        return
    if not members:
        findings.append(f"{path}: sh:in is empty (unsatisfiable)")
        return
    matcher = None
    pattern = shapes.value(pshape, SH.pattern)
    if isinstance(pattern, Literal):
        matcher = _compile_pattern(pattern, shapes.value(pshape, SH.flags))
        if matcher is None:
            findings.append(f"{path}: invalid sh:pattern")
    taking_part = [
        _local(pred) for pred in _MEMBER_CONSTRAINTS
        if shapes.value(pshape, pred) is not None and not (pred == SH.pattern and matcher is None)
    ]
    if not taking_part:
        return
    if not any(_admissible(shapes, pshape, m, matcher) for m in members):
        findings.append(
            f"{path}: no member of sh:in satisfies {', '.join(taking_part)} (unsatisfiable)"
        )


def check_alignment(
    shapes: Graph,
    ontology: Graph,
    covered_roots: tuple[str, ...],
    covered_namespaces: tuple[str, ...] = (),
) -> LevelResult:
    """Level 3: every targetClass/path IRI exists in the ontology; every class under a
    covered root, and every class in a covered namespace, has a NodeShape targeting it."""
    findings: list[str] = []
    classes = set(ontology.subjects(RDF.type, OWL.Class)) | set(
        ontology.subjects(RDF.type, RDFS.Class)
    )
    properties = (
        set(ontology.subjects(RDF.type, OWL.DatatypeProperty))
        | set(ontology.subjects(RDF.type, OWL.ObjectProperty))
        | set(ontology.subjects(RDF.type, RDF.Property))
    )
    targeted: set[Node] = set()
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
    for ns in covered_namespaces:
        for cls in sorted(classes, key=str):
            if str(cls).startswith(ns) and cls not in targeted:
                findings.append(f"{_local(cls)}: no shape targets this class")
    return LevelResult(name="alignment", ok=not findings, findings=findings)


def _subclasses(ontology: Graph, root: Node) -> set[Node]:
    found: set[Node] = set()
    frontier: list[Node] = [root]
    while frontier:
        current = frontier.pop()
        for sub in ontology.subjects(RDFS.subClassOf, current):
            if sub not in found:
                found.add(sub)
                frontier.append(sub)
    return found


def verify_profile(profile: str, loader: OntologyLoader) -> VerificationReport:
    shapes = loader.shapes_for(profile)
    entry = loader.entry(profile)
    report = VerificationReport(profile=profile)
    report.levels.append(check_meta_shacl(shapes))
    report.levels.append(check_satisfiability(shapes))
    report.levels.append(
        check_alignment(shapes, loader.ontology(), entry.covered_roots, entry.covered_namespaces)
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
