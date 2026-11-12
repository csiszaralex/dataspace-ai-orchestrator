"""Profile registry (ontology/profiles.json), SHACL shapes, JSON-LD contexts (cached)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from rdflib import Graph, URIRef
from rdflib.namespace import RDFS

ONTOLOGY_DIR = Path(__file__).parent.parent.parent / "ontology"
REGISTRY_FILE = ONTOLOGY_DIR / "profiles.json"


@dataclass(frozen=True)
class ProfileEntry:
    iri: str
    shapes: str
    context: str
    kind: str
    covered_roots: tuple[str, ...]
    covered_namespaces: tuple[str, ...]


@lru_cache(maxsize=1)
def _registry() -> tuple[dict[str, str], dict[str, ProfileEntry]]:
    with open(REGISTRY_FILE, encoding="utf-8") as fh:
        raw = json.load(fh)
    prefixes = {str(k): str(v) for k, v in raw["prefixes"].items()}
    profiles = {
        name: ProfileEntry(
            iri=str(e["iri"]),
            shapes=str(e["shapes"]),
            context=str(e["context"]),
            kind=str(e.get("kind", "record")),
            covered_roots=tuple(e.get("covered_roots", [])),
            covered_namespaces=tuple(e.get("covered_namespaces", [])),
        )
        for name, e in raw["profiles"].items()
    }
    return prefixes, profiles


class OntologyLoader:
    """Resolves a profile name (e.g. ``edu:CourseGradeRecord``) to its artefacts."""

    @property
    def prefixes(self) -> dict[str, str]:
        return _registry()[0]

    def profiles(self, kind: str | None = None) -> list[str]:
        entries = _registry()[1]
        return [name for name, e in entries.items() if kind is None or e.kind == kind]

    def entry(self, profile: str) -> ProfileEntry:
        try:
            return _registry()[1][profile]
        except KeyError as exc:
            raise KeyError(f"Unknown domain profile: {profile}") from exc

    def iri_for(self, profile: str) -> str:
        return self.entry(profile).iri

    def shorten(self, iri: object) -> str:
        """Full IRI -> ``prefix:local`` for registered prefixes, else the local name."""
        if iri is None:
            return ""
        s = str(iri)
        for prefix, base in self.prefixes.items():
            if s.startswith(base):
                return f"{prefix}:{s[len(base):]}"
        if "#" in s:
            return s.rsplit("#", 1)[1]
        if "/" in s:
            return s.rsplit("/", 1)[1]
        return s

    @lru_cache(maxsize=8)
    def shapes_for(self, profile: str) -> Graph:
        graph = Graph()
        graph.parse(ONTOLOGY_DIR / self.entry(profile).shapes, format="turtle")
        return graph

    @lru_cache(maxsize=8)
    def context_for(self, profile: str) -> dict[str, Any]:
        with open(ONTOLOGY_DIR / self.entry(profile).context, encoding="utf-8") as fh:
            return json.load(fh)

    def unmapped_keys(self, profile: str, payload: dict[str, Any]) -> list[str]:
        """The payload's top-level keys (``@``-keywords aside) that the profile's JSON-LD context
        does not map; an unknown profile maps none."""
        try:
            terms = self.context_for(profile)["@context"]
        except KeyError:
            terms = {}
        return [key for key in payload if not key.startswith("@") and key not in terms]

    @lru_cache(maxsize=1)
    def ontology(self) -> Graph:
        """Union of every ``*-ontology.ttl`` under the ontology directory."""
        graph = Graph()
        for path in sorted(ONTOLOGY_DIR.glob("*-ontology.ttl")):
            graph.parse(path, format="turtle")
        return graph

    def comment_for(self, profile: str) -> str:
        value = self.ontology().value(URIRef(self.iri_for(profile)), RDFS.comment)
        return str(value) if value is not None else ""
