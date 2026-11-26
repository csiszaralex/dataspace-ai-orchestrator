"""Seeded defects of SHACL shapes graphs, for the mutation score of the formal verifier.

Each mutant is a copy of the shapes graph with exactly one defect. The expected level of a
mutant is the level of its operator, fixed in `OPERATORS`; it never comes from the verifier.
Operators with `in_scope=True` seed the defect classes fixed before the measurement: a
constraint that breaks the SHACL vocabulary, a contradictory minimum and maximum, an IRI the
ontology does not have. They make up the mutation score.

Operators with `in_scope=False` seed two further kinds of unsatisfiable constraint: an empty
`sh:in` list, and a `sh:pattern` that no member of the `sh:in` list matches. The docstring of
`validator.verify_shapes.check_satisfiability` is worded for any constraint that no value can
satisfy, but its code compares only the minimum and maximum pairs and the datatypes of one
path. These mutants therefore measure a limit of that level; they are generated and measured,
and reported apart from the mutation score.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal as LiteralType

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import RDF, XSD, Namespace
from rdflib.term import Node

SH = Namespace("http://www.w3.org/ns/shacl#")

Level = LiteralType["meta-shacl", "satisfiability", "alignment"]
UNKNOWN_SUFFIX = "_doesNotExist"
# A pattern no realistic enumeration member matches; `pattern_never_matches_enum` checks it.
NEVER_MATCHING_PATTERN = "^<<no-such-value>>$"
NUMERIC_DATATYPES = frozenset(
    XSD[name] for name in (
        "integer", "int", "long", "short", "byte", "decimal", "double", "float",
        "nonNegativeInteger", "positiveInteger", "nonPositiveInteger", "negativeInteger",
        "unsignedInt", "unsignedLong", "unsignedShort", "unsignedByte",
    )
)


@dataclass(frozen=True)
class ShapeMutant:
    shapes_file: str
    level: Level
    operator: str
    site: str
    in_scope: bool
    graph: Graph


@dataclass(frozen=True)
class _Site:
    name: str
    node: Node  # the property shape, or the target class IRI
    parent: Node  # the node shape


@dataclass(frozen=True)
class Operator:
    name: str
    level: Level
    in_scope: bool
    kind: LiteralType["property", "target"]
    applies: Callable[[Graph, _Site], bool]
    apply: Callable[[Graph, _Site], None]


def _local(term: object) -> str:
    text = str(term)
    return text.rsplit("#", 1)[-1] if "#" in text else text.rsplit("/", 1)[-1]


def _int(graph: Graph, node: Node, predicate: URIRef) -> int | None:
    value = graph.value(node, predicate)
    if isinstance(value, Literal) and isinstance(value.toPython(), int):
        return int(value.toPython())
    return None


def _replace(graph: Graph, subject: Node, predicate: URIRef, value: Node) -> None:
    graph.remove((subject, predicate, None))
    graph.add((subject, predicate, value))


def _list_items(graph: Graph, head: Node) -> list[Node]:
    items: list[Node] = []
    node: Node | None = head
    while node is not None and node != RDF.nil:
        first = graph.value(node, RDF.first)
        if first is not None:
            items.append(first)
        node = graph.value(node, RDF.rest)
    return items


def _drop_list(graph: Graph, head: Node) -> None:
    node: Node | None = head
    while node is not None and node != RDF.nil:
        rest = graph.value(node, RDF.rest)
        graph.remove((node, None, None))
        node = rest


# --- operators -------------------------------------------------------------------------

def _has(predicate: URIRef) -> Callable[[Graph, _Site], bool]:
    return lambda g, s: g.value(s.node, predicate) is not None


def _literal_of(predicate: URIRef) -> Callable[[Graph, _Site], None]:
    def apply(g: Graph, s: _Site) -> None:
        _replace(g, s.node, predicate, Literal(str(g.value(s.node, predicate))))

    return apply


def _set_mincount_not_integer(g: Graph, s: _Site) -> None:
    _replace(g, s.node, SH.minCount, Literal("abc"))


def _both_ints(lo: URIRef, hi: URIRef) -> Callable[[Graph, _Site], bool]:
    return lambda g, s: _int(g, s.node, lo) is not None and _int(g, s.node, hi) is not None


def _lo_over_hi(lo: URIRef, hi: URIRef) -> Callable[[Graph, _Site], None]:
    def apply(g: Graph, s: _Site) -> None:
        bound = _int(g, s.node, hi)
        assert bound is not None
        _replace(g, s.node, lo, Literal(bound + 1))

    return apply


def _numeric_without_exclusive(g: Graph, s: _Site) -> bool:
    return (
        g.value(s.node, SH.datatype) in NUMERIC_DATATYPES
        and g.value(s.node, SH.minExclusive) is None
        and g.value(s.node, SH.maxExclusive) is None
    )


def _add_equal_exclusive_bounds(g: Graph, s: _Site) -> None:
    g.add((s.node, SH.minExclusive, Literal(1)))
    g.add((s.node, SH.maxExclusive, Literal(1)))


def _path_is_iri(g: Graph, s: _Site) -> bool:
    return isinstance(g.value(s.node, SH.path), URIRef)


def _suffix_path(g: Graph, s: _Site) -> None:
    _replace(g, s.node, SH.path, URIRef(f"{g.value(s.node, SH.path)}{UNKNOWN_SUFFIX}"))


def _suffix_target(g: Graph, s: _Site) -> None:
    g.remove((s.parent, SH.targetClass, s.node))
    g.add((s.parent, SH.targetClass, URIRef(f"{s.node}{UNKNOWN_SUFFIX}")))


def _has_nonempty_in(g: Graph, s: _Site) -> bool:
    return g.value(s.node, SH["in"]) not in (None, RDF.nil)


def _empty_in_list(g: Graph, s: _Site) -> None:
    head = g.value(s.node, SH["in"])
    assert head is not None
    _drop_list(g, head)
    _replace(g, s.node, SH["in"], RDF.nil)


def _enum_not_matched_by_seeded_pattern(g: Graph, s: _Site) -> bool:
    if not _has_nonempty_in(g, s):
        return False
    head = g.value(s.node, SH["in"])
    assert head is not None
    # The seeded pattern must really match no member, or the defect would not be one.
    return all(re.search(NEVER_MATCHING_PATTERN, str(item)) is None
               for item in _list_items(g, head))


def _add_never_matching_pattern(g: Graph, s: _Site) -> None:
    _replace(g, s.node, SH.pattern, Literal(NEVER_MATCHING_PATTERN))


OPERATORS: tuple[Operator, ...] = (
    Operator("mincount_not_integer", "meta-shacl", True, "property",
             _has(SH.minCount), _set_mincount_not_integer),
    Operator("datatype_is_literal", "meta-shacl", True, "property",
             _has(SH.datatype), _literal_of(SH.datatype)),
    Operator("path_is_literal", "meta-shacl", True, "property",
             _path_is_iri, _literal_of(SH.path)),
    Operator("min_over_max_count", "satisfiability", True, "property",
             _both_ints(SH.minCount, SH.maxCount), _lo_over_hi(SH.minCount, SH.maxCount)),
    Operator("min_over_max_inclusive", "satisfiability", True, "property",
             _both_ints(SH.minInclusive, SH.maxInclusive),
             _lo_over_hi(SH.minInclusive, SH.maxInclusive)),
    Operator("equal_exclusive_bounds", "satisfiability", True, "property",
             _numeric_without_exclusive, _add_equal_exclusive_bounds),
    Operator("unknown_path", "alignment", True, "property", _path_is_iri, _suffix_path),
    Operator("unknown_target_class", "alignment", True, "target",
             lambda g, s: True, _suffix_target),
    Operator("empty_in_list", "satisfiability", False, "property",
             _has_nonempty_in, _empty_in_list),
    Operator("pattern_never_matches_enum", "satisfiability", False, "property",
             _enum_not_matched_by_seeded_pattern, _add_never_matching_pattern),
)


# --- sites -----------------------------------------------------------------------------

def _content_key(graph: Graph, node: Node) -> tuple[tuple[str, str], ...]:
    """Order of property shapes that look alike by name; free of blank-node ids."""
    return tuple(sorted((str(p), str(o)) for p, o in graph.predicate_objects(node)
                        if not isinstance(o, BNode)))


def _sites(graph: Graph, kind: str) -> list[_Site]:
    found: list[tuple[str, tuple[tuple[str, str], ...], _Site]] = []
    for shape in graph.subjects(RDF.type, SH.NodeShape):
        shape_name = _local(shape) if isinstance(shape, URIRef) else "_"
        if kind == "target":
            for target in graph.objects(shape, SH.targetClass):
                name = f"{shape_name}->{_local(target)}"
                found.append((name, (), _Site(name, target, shape)))
            continue
        for pshape in graph.objects(shape, SH.property):
            path = graph.value(pshape, SH.path)
            name = f"{shape_name}/{_local(path) if path is not None else '_'}"
            found.append((name, _content_key(graph, pshape), _Site(name, pshape, shape)))
    found.sort(key=lambda item: (item[0], item[1]))
    sites: list[_Site] = []
    seen: dict[str, int] = {}
    for name, _, site in found:
        seen[name] = seen.get(name, 0) + 1
        unique = name if seen[name] == 1 else f"{name}#{seen[name]}"
        sites.append(_Site(unique, site.node, site.parent))
    return sites


def shape_mutants(shapes: Graph, shapes_file: str) -> Iterator[ShapeMutant]:
    """Every defect of every operator at every site where it applies, in a fixed order.

    The order is by operator (as in `OPERATORS`), then by site name; `shapes` is not modified.
    """
    sites = {kind: _sites(shapes, kind) for kind in ("property", "target")}
    for operator in OPERATORS:
        for site in sites[operator.kind]:
            if not operator.applies(shapes, site):
                continue
            mutated = Graph()
            for triple in shapes:
                mutated.add(triple)
            operator.apply(mutated, site)
            yield ShapeMutant(
                shapes_file=shapes_file, level=operator.level, operator=operator.name,
                site=site.name, in_scope=operator.in_scope, graph=mutated,
            )
