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
from rdflib.namespace import RDF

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


def verify_profile(profile: str, loader: OntologyLoader) -> VerificationReport:
    shapes = loader.shapes_for(profile)
    report = VerificationReport(profile=profile)
    report.levels.append(check_meta_shacl(shapes))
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
