"""Layer 1: turn a JSON payload into an RDF graph using a JSON-LD context.

If the payload does not declare a dict `@context` (absent, or a string/remote reference, which is
replaced by the profile's context), we inline the ontology-side context
that corresponds to the requested domain profile. (Document profiles never get here with a
provider context: the Aggregator strips `@context`/`@id`/`@type` from them first.)
The `@type` is always set to the profile IRI (the profile is the hypothesis being tested).
This means a plain JSON shape coming from the catalog can be validated against SHACL shapes
without the provider having to know JSON-LD.
"""

import json
from copy import deepcopy
from typing import Any

from rdflib import Graph

from ..ontology_loader import OntologyLoader

_JSONLD_KEYS = {"@context", "@id", "@type"}


def strip_jsonld(value: Any) -> Any:
    """Drop @context/@id/@type everywhere: the profile under test supplies the context, and a
    provider's (possibly remote) context or nested scoped contexts must not change the
    hypothesis."""
    if isinstance(value, dict):
        return {k: strip_jsonld(v) for k, v in value.items() if k not in _JSONLD_KEYS}
    if isinstance(value, list):
        return [strip_jsonld(v) for v in value]
    return value


class StructuralError(Exception):
    """Raised when the payload cannot be lifted to an RDF graph."""


def to_rdf_graph(
    payload: dict[str, Any],
    profile: str,
    loader: OntologyLoader,
) -> tuple[Graph, bool]:
    """Convert ``payload`` to an rdflib Graph.

    Returns (graph, was_inlined). ``was_inlined`` is True when this function
    injected the context (i.e. the payload did not bring its own).
    """
    try:
        context = loader.context_for(profile)
    except KeyError as exc:
        raise StructuralError(f"unknown profile: {profile}") from exc

    enriched = deepcopy(payload)
    inlined = False
    # Only a dict @context is honoured; a string (remote document) would make rdflib fetch it
    # over HTTP from inside the validator, so it is replaced by the profile's own context.
    if not isinstance(enriched.get("@context"), dict):
        enriched["@context"] = context["@context"]
        inlined = True
    # The profile is the hypothesis under test: always type the node with the profile IRI so
    # the profile's NodeShape has a focus node (a foreign @type would yield a false VALID).
    enriched["@type"] = loader.iri_for(profile)

    graph = Graph()
    try:
        graph.parse(data=json.dumps(enriched), format="json-ld")
    except Exception as exc:  # rdflib raises a wide variety
        raise StructuralError(f"JSON-LD parse failed: {exc}") from exc

    return graph, inlined
