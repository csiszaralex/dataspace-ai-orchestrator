"""Seeded defects of valid records, for block B1 of the validator's accuracy.

The valid starting records come from `evalkit.record_sources`. `record_mutants` copies one and
seeds exactly one kind of defect into it. Its operators and their expectations are read
from the profile's shapes graph and the operator table below, never from the validator: this
module does not import the `Aggregator`. Whether the validator agrees is the measured value.

Only the top-level property shapes of the profile's node shape are mutated. A constraint that
sits under `sh:node`, or one no operator targets, is listed by `profile_constraints` so that the
report can count it as not exercised.
"""

import copy
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from rdflib import Graph, URIRef
from rdflib import Literal as RdfLiteral
from rdflib.namespace import RDF, XSD, Namespace
from rdflib.term import Node
from validator.models import ValidationResult
from validator.ontology_loader import OntologyLoader

SH = Namespace("http://www.w3.org/ns/shacl#")

Outcome = Literal["conforms", "conforms_with_warning", "nonconforming"]
OUTCOMES: tuple[Outcome, ...] = ("conforms", "conforms_with_warning", "nonconforming")

# Defect operators: the name, the constraint component it breaks and that constraint's
# severity. The neutral operators break none.
DEFECT_OPERATORS: dict[str, tuple[str, str]] = {
    "drop_required": ("minCount", "Violation"),
    "drop_three_required": ("minCount", "Violation"),
    "wrong_datatype": ("datatype", "Violation"),
    "break_pattern": ("pattern", "Violation"),
    "value_outside_in": ("in", "Violation"),
    "below_min": ("minInclusive", "Violation"),
    "above_max": ("maxInclusive", "Violation"),
    "too_short": ("minLength", "Violation"),
    "repeat_single_valued": ("maxCount", "Violation"),
    "drop_warning_level": ("minCount", "Warning"),
}
NEUTRAL_OPERATORS: tuple[str, ...] = ("add_unknown_key", "reorder_keys", "drop_optional")
OPERATORS: tuple[str, ...] = (*DEFECT_OPERATORS, *NEUTRAL_OPERATORS)
# Operators whose mutant carries several defects at once (B3 uses the single-defect ones).
MULTI_DEFECT_OPERATORS: frozenset[str] = frozenset({"drop_three_required"})
# `expected_status` per operator: the seeded defect's status in the validator's taxonomy; None
# where the taxonomy defines none. A neutral mutant and drop_warning_level keep a valid seed's
# status, VALID (a conforming record is VALID without the AI layer).
EXPECTED_STATUS: dict[str, str | None] = {
    "drop_required": "INVALID_MISSING_REQUIRED",
    "drop_three_required": "INVALID_SEMANTIC_MISMATCH",
    "drop_warning_level": "VALID",
    **{name: "VALID" for name in NEUTRAL_OPERATORS},
}
# At least this many required paths dropped at once: the semantic-mismatch heuristic's bar,
# `validator.aggregator._SEMANTIC_MISMATCH_THRESHOLD`, as the status taxonomy defines it.
DROP_THREE = 3
WHOLE_RECORD = "*"  # the `path` of a mutant that changes no single property
PATH_SEPARATOR = ","  # joins the paths of a drop_three_required mutant
UNKNOWN_KEY = "evalUnmappedKey"
OUTSIDE_IN_VALUE = "evalOutsideValue"
PATTERN_BREAKERS = ("!", "?", " ")
# Only the constraint components; the other SHACL terms of a property shape describe it.
_NOT_CONSTRAINTS = frozenset(SH[t] for t in (
    "path", "message", "severity", "name", "description", "order", "group", "deactivated",
    "property",
))


@dataclass(frozen=True)
class RecordMutant:
    profile: str
    seed_id: str
    operator: str
    path: str
    expected: Outcome
    expected_status: str | None
    record: dict[str, Any]


@dataclass(frozen=True)
class Constraint:
    """One constraint component of a profile's shapes; `nested` when under `sh:node`."""

    path: str
    component: str
    severity: str
    nested: bool


def outcome_of(result: ValidationResult) -> Outcome:
    if not result.structurally_valid or not result.shacl_conforms:
        return "nonconforming"
    violations = result.shacl_violations
    if violations and all(v.severity == "Warning" for v in violations):
        return "conforms_with_warning"
    return "conforms"


# --- the profile's shapes ------------------------------------------------------------------

@dataclass(frozen=True)
class _Property:
    path: str  # prefixed, as `OntologyLoader.shorten` gives it
    severity: str
    constraints: dict[str, Node]  # component local name -> value


def _local(term: object) -> str:
    text = str(term)
    return text.rsplit("#", 1)[-1] if "#" in text else text.rsplit("/", 1)[-1]


def _severity(graph: Graph, shape: Node) -> str:
    value = graph.value(shape, SH.severity)
    return _local(value) if value is not None else "Violation"


def _constraints(graph: Graph, shape: Node) -> dict[str, Node]:
    return {_local(p): o for p, o in graph.predicate_objects(shape)
            if str(p).startswith(str(SH)) and p not in _NOT_CONSTRAINTS}


def _node_shapes(graph: Graph, profile: str, loader: OntologyLoader) -> list[Node]:
    target = URIRef(loader.iri_for(profile))
    return sorted(graph.subjects(SH.targetClass, target), key=str)


def _properties(graph: Graph, shape: Node, loader: OntologyLoader) -> list[_Property]:
    found = [
        _Property(loader.shorten(graph.value(p, SH.path)), _severity(graph, p),
                  _constraints(graph, p))
        for p in graph.objects(shape, SH.property)
    ]
    return sorted(found, key=lambda p: (p.path, p.severity, sorted(p.constraints)))


def _top_properties(profile: str, loader: OntologyLoader) -> list[_Property]:
    graph = loader.shapes_for(profile)
    return [p for shape in _node_shapes(graph, profile, loader)
            for p in _properties(graph, shape, loader)]


def profile_constraints(profile: str, loader: OntologyLoader) -> list[Constraint]:
    """Every constraint component of the profile's node shape, the ones reached through
    `sh:node` included (marked `nested`), deduplicated and sorted."""
    graph = loader.shapes_for(profile)
    found: set[Constraint] = set()
    visited: set[Node] = set()

    def nested_shape(shape: Node, via_path: str) -> None:
        if shape in visited:
            return
        visited.add(shape)
        for component in _constraints(graph, shape):
            found.add(Constraint(via_path, component, _severity(graph, shape), True))
        for prop in graph.objects(shape, SH.property):
            path = loader.shorten(graph.value(prop, SH.path))
            for component, value in _constraints(graph, prop).items():
                found.add(Constraint(path, component, _severity(graph, prop), True))
                if component == "node":
                    nested_shape(value, path)

    for shape in _node_shapes(graph, profile, loader):
        for prop in graph.objects(shape, SH.property):
            path = loader.shorten(graph.value(prop, SH.path))
            for component, value in _constraints(graph, prop).items():
                found.add(Constraint(path, component, _severity(graph, prop), False))
                if component == "node":
                    nested_shape(value, path)
    return sorted(found, key=lambda c: (c.nested, c.path, c.component, c.severity))


# --- JSON keys of the paths ----------------------------------------------------------------

def _key_of_path(profile: str, record: dict[str, Any], loader: OntologyLoader) -> dict[str, str]:
    """Prefixed path -> the JSON key that the structural layer lifts to it.

    A record profile honours a dict `@context` of the record itself; otherwise (and always for
    a document profile, whose `@context` the Aggregator strips) the profile's context applies,
    as in `validator.layers.structural.to_rdf_graph`.
    """
    own = record.get("@context")
    if loader.entry(profile).kind == "record" and isinstance(own, dict):
        context = own
    else:
        context = loader.context_for(profile)["@context"]
    keys: dict[str, str] = {}
    for term, definition in context.items():
        if term.startswith("@"):
            continue
        iri = definition.get("@id") if isinstance(definition, dict) else definition
        if not isinstance(iri, str):
            continue
        prefix, _, rest = iri.partition(":")
        if rest and isinstance(context.get(prefix), str):
            iri = context[prefix] + rest
        keys.setdefault(loader.shorten(iri), term)
    return keys


def _values(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return [v for v in value if v is not None]
    return [value]


def _int(node: Node | None) -> int | None:
    if isinstance(node, RdfLiteral) and isinstance(node.toPython(), int):
        return int(node.toPython())
    return None


def _list_items(graph: Graph, head: Node) -> list[Any]:
    items: list[Any] = []
    node: Node | None = head
    while node is not None and node != RDF.nil:
        first = graph.value(node, RDF.first)
        if isinstance(first, RdfLiteral):
            items.append(first.toPython())
        elif first is not None:
            items.append(str(first))
        node = graph.value(node, RDF.rest)
    return items


def seed_outcome(profile: str, record: dict[str, Any], loader: OntologyLoader) -> Outcome:
    """A valid record's expected outcome, from the profile's warning-level constraints alone.

    A seed is valid by assumption (the precondition checks it), so the only open question is
    whether it carries a warning: a top-level `sh:Warning` minCount or minLength it does not
    meet. Warning-level constraints under `sh:node` are not read (they are not exercised).
    """
    keys = _key_of_path(profile, record, loader)
    for prop in _top_properties(profile, loader):
        key = keys.get(prop.path)
        if prop.severity != "Warning" or key is None:
            continue
        values = _values(record.get(key))
        min_count = _int(prop.constraints.get("minCount"))
        if min_count is not None and len(values) < min_count:
            return "conforms_with_warning"
        min_length = _int(prop.constraints.get("minLength"))
        if min_length is not None and any(isinstance(v, str) and len(v) < min_length
                                          for v in values):
            return "conforms_with_warning"
    return "conforms"


# --- the operators -------------------------------------------------------------------------

@dataclass(frozen=True)
class _Seed:
    profile: str
    kind: str
    record: dict[str, Any]
    props: list[_Property]
    keys: dict[str, str]
    graph: Graph

    def key(self, prop: _Property) -> str | None:
        key = self.keys.get(prop.path)
        return key if key is not None and key in self.record else None

    def merged(self, path: str) -> dict[str, Node]:
        """The constraints of every top-level shape on `path`, for a second valid value."""
        merged: dict[str, Node] = {}
        for prop in self.props:
            if prop.path == path:
                merged.update(prop.constraints)
        return merged

    def required(self, path: str, severity: str | None = None) -> bool:
        return any(p.path == path and (_int(p.constraints.get("minCount")) or 0) >= 1
                   and (severity is None or p.severity == severity) for p in self.props)

    def warned(self, path: str) -> bool:
        return any(p.path == path and p.severity == "Warning" for p in self.props)


Site = tuple[str, dict[str, Any]]  # (path, mutated record)


def _without(record: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: copy.deepcopy(v) for k, v in record.items() if k not in keys}


def _with(record: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(record)
    out[key] = value
    return out


def _like(old: Any, new: Any) -> Any:
    """`new` in the shape of `old`: a one-item list when the old value was a list."""
    return [new] if isinstance(old, list) else new


def _violation_sites(seed: _Seed, component: str) -> Iterator[tuple[_Property, str]]:
    seen: set[str] = set()
    for prop in seed.props:
        key = seed.key(prop)
        if (prop.severity == "Violation" and component in prop.constraints and key is not None
                and prop.path not in seen):
            seen.add(prop.path)
            yield prop, key


def _drop_required(seed: _Seed) -> Iterator[Site]:
    for prop, key in _violation_sites(seed, "minCount"):
        if (_int(prop.constraints["minCount"]) or 0) >= 1:
            yield prop.path, _without(seed.record, key)


def _drop_three_required(seed: _Seed) -> Iterator[Site]:
    if seed.kind != "record":
        return
    path_of = {key: path for path, key in seed.keys.items()}
    required = [key for key in seed.record
                if key in path_of and seed.required(path_of[key], "Violation")]
    if len(required) >= DROP_THREE:
        dropped = required[:DROP_THREE]
        yield PATH_SEPARATOR.join(path_of[k] for k in dropped), _without(seed.record, *dropped)


def _is_nested(value: Any) -> bool:
    return any(isinstance(v, dict) for v in _values(value))


def _wrong_datatype(seed: _Seed) -> Iterator[Site]:
    for prop, key in _violation_sites(seed, "datatype"):
        old = seed.record[key]
        if _is_nested(old):
            continue
        datatype = prop.constraints["datatype"]
        wrong: Any = 42 if datatype == XSD.string else f"not-a-{_local(datatype)}"
        yield prop.path, _with(seed.record, key, wrong)


def _break_pattern(seed: _Seed) -> Iterator[Site]:
    for prop, key in _violation_sites(seed, "pattern"):
        pattern = str(prop.constraints["pattern"])
        flags = re.IGNORECASE if "i" in str(prop.constraints.get("flags", "")) else 0
        breaker = next((b for b in PATTERN_BREAKERS if re.search(pattern, b, flags) is None),
                       None)
        if breaker is not None:
            yield prop.path, _with(seed.record, key, _like(seed.record[key], breaker))


def _value_outside_in(seed: _Seed) -> Iterator[Site]:
    for prop, key in _violation_sites(seed, "in"):
        members = _list_items(seed.graph, prop.constraints["in"])
        if OUTSIDE_IN_VALUE not in members:
            yield prop.path, _with(seed.record, key, _like(seed.record[key], OUTSIDE_IN_VALUE))


def _bound(component: str, step: int) -> Callable[[_Seed], Iterator[Site]]:
    def sites(seed: _Seed) -> Iterator[Site]:
        for prop, key in _violation_sites(seed, component):
            bound = prop.constraints[component]
            value = bound.toPython() if isinstance(bound, RdfLiteral) else None
            if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
                continue
            # A decimal bound ("0.0" in Turtle) becomes a JSON float; an integer one stays int.
            outside = value + step if isinstance(value, int) else float(value) + step
            yield prop.path, _with(seed.record, key, _like(seed.record[key], outside))

    return sites


def _too_short(seed: _Seed) -> Iterator[Site]:
    for prop, key in _violation_sites(seed, "minLength"):
        length = _int(prop.constraints["minLength"])
        if length is not None and length >= 1:
            yield prop.path, _with(seed.record, key, _like(seed.record[key], "x" * (length - 1)))


def _next_moment(text: str) -> str | None:
    try:
        return (date.fromisoformat(text) + timedelta(days=1)).isoformat()
    except ValueError:
        pass
    try:
        moment = datetime.fromisoformat(text) + timedelta(seconds=1)
    except ValueError:
        return None
    shifted = moment.isoformat()
    return shifted.replace("+00:00", "Z") if text.endswith("Z") else shifted


def _second_value(value: Any, constraints: dict[str, Node], graph: Graph) -> Any:
    """Another value that meets the same constraints as `value`; None when none is found."""
    if isinstance(value, dict):
        return copy.deepcopy(value)
    if isinstance(value, bool):
        return not value
    if "in" in constraints:
        return next((m for m in _list_items(graph, constraints["in"]) if m != value), None)
    low = constraints.get("minInclusive")
    high = constraints.get("maxInclusive")
    low_v = low.toPython() if isinstance(low, RdfLiteral) else None
    high_v = high.toPython() if isinstance(high, RdfLiteral) else None
    if isinstance(value, int | float):
        for candidate in (value + 1, value - 1, low_v, high_v):
            if (candidate is not None and candidate != value
                    and (low_v is None or candidate >= low_v)
                    and (high_v is None or candidate <= high_v)):
                return type(value)(candidate)
        return None
    if isinstance(value, str):
        pattern = constraints.get("pattern")
        min_length = _int(constraints.get("minLength")) or 0
        for candidate in (_next_moment(value), value + "2"):
            if (candidate is not None and len(candidate) >= min_length
                    and (pattern is None or re.search(str(pattern), candidate) is not None)):
                return candidate
    return None


def _repeat_single_valued(seed: _Seed) -> Iterator[Site]:
    for prop, key in _violation_sites(seed, "maxCount"):
        if _int(prop.constraints["maxCount"]) != 1:
            continue
        values = _values(seed.record[key])
        if len(values) != 1:
            continue
        second = _second_value(values[0], seed.merged(prop.path), seed.graph)
        if second is not None:
            yield prop.path, _with(seed.record, key, [copy.deepcopy(values[0]), second])


def _drop_warning_level(seed: _Seed) -> Iterator[Site]:
    seen: set[str] = set()
    for prop in seed.props:
        key = seed.key(prop)
        if (prop.severity == "Warning" and (_int(prop.constraints.get("minCount")) or 0) >= 1
                and key is not None and not seed.required(prop.path, "Violation")
                and prop.path not in seen):
            seen.add(prop.path)
            yield prop.path, _without(seed.record, key)


def _add_unknown_key(seed: _Seed) -> Iterator[Site]:
    if UNKNOWN_KEY not in seed.record and UNKNOWN_KEY not in seed.keys.values():
        yield WHOLE_RECORD, _with(seed.record, UNKNOWN_KEY, "eval")


def _reorder_keys(seed: _Seed) -> Iterator[Site]:
    if len(seed.record) >= 2:
        yield WHOLE_RECORD, {k: copy.deepcopy(v) for k, v in reversed(seed.record.items())}


def _drop_optional(seed: _Seed) -> Iterator[Site]:
    """Each present key that maps to a path with no minCount and no warning-level constraint:
    dropping it changes nothing a shape asks for."""
    path_of = {key: path for path, key in seed.keys.items()}
    for key in seed.record:
        path = path_of.get(key)
        if path is not None and not seed.required(path) and not seed.warned(path):
            yield path, _without(seed.record, key)


_SITES: dict[str, Callable[[_Seed], Iterator[Site]]] = {
    "drop_required": _drop_required,
    "drop_three_required": _drop_three_required,
    "wrong_datatype": _wrong_datatype,
    "break_pattern": _break_pattern,
    "value_outside_in": _value_outside_in,
    "below_min": _bound("minInclusive", -1),
    "above_max": _bound("maxInclusive", +1),
    "too_short": _too_short,
    "repeat_single_valued": _repeat_single_valued,
    "drop_warning_level": _drop_warning_level,
    "add_unknown_key": _add_unknown_key,
    "reorder_keys": _reorder_keys,
    "drop_optional": _drop_optional,
}


def record_mutants(profile: str, seed_id: str, record: dict[str, Any],
                   loader: OntologyLoader) -> Iterator[RecordMutant]:
    """Every mutant of every operator at every site, in `OPERATORS` order then shape order.

    `record` is not modified; each mutant owns its record.
    """
    seed = _Seed(profile, loader.entry(profile).kind, record, _top_properties(profile, loader),
                 _key_of_path(profile, record, loader), loader.shapes_for(profile))
    own = seed_outcome(profile, record, loader)
    for operator in OPERATORS:
        if operator in NEUTRAL_OPERATORS:
            expected: Outcome = own
        elif operator == "drop_warning_level":
            expected = "conforms_with_warning"
        else:
            expected = "nonconforming"
        for path, mutated in _SITES[operator](seed):
            yield RecordMutant(profile, seed_id, operator, path, expected,
                               EXPECTED_STATUS.get(operator), mutated)


def top_level_keys(profile: str, loader: OntologyLoader) -> set[str]:
    """The JSON keys (under the profile's own context) of every top-level shape path."""
    keys = _key_of_path(profile, {}, loader)
    return {keys[p.path] for p in _top_properties(profile, loader) if p.path in keys}
