"""Loads ontology TTL files, SHACL shapes, and JSON-LD contexts (cached)."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from rdflib import Graph

ONTOLOGY_DIR = Path(__file__).parent.parent.parent / "ontology"

_PROFILE_REGISTRY = {
    "edu:CourseGradeRecord": {
        "shapes": "education-shapes.ttl",
        "context": "contexts/course-grade.jsonld",
    },
}


class OntologyLoader:
    """Resolves a profile IRI to its SHACL graph and JSON-LD context."""

    def profiles(self) -> list[str]:
        return list(_PROFILE_REGISTRY.keys())

    @lru_cache(maxsize=8)
    def shapes_for(self, profile: str) -> Graph:
        entry = _PROFILE_REGISTRY.get(profile)
        if entry is None:
            raise KeyError(f"Unknown domain profile: {profile}")
        graph = Graph()
        graph.parse(ONTOLOGY_DIR / entry["shapes"], format="turtle")
        return graph

    @lru_cache(maxsize=8)
    def context_for(self, profile: str) -> dict[str, Any]:
        entry = _PROFILE_REGISTRY.get(profile)
        if entry is None:
            raise KeyError(f"Unknown domain profile: {profile}")
        with open(ONTOLOGY_DIR / entry["context"], encoding="utf-8") as fh:
            return json.load(fh)

    @lru_cache(maxsize=1)
    def ontology(self) -> Graph:
        """Union of every ``*-ontology.ttl`` under the ontology directory."""
        graph = Graph()
        for path in sorted(ONTOLOGY_DIR.glob("*-ontology.ttl")):
            graph.parse(path, format="turtle")
        return graph
