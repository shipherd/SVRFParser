"""Multiword heads used by the expression parsers, not by directive parsing."""

from .svrf_spec import PARSER_SPEC
from .operation_schema import SELECTION_CONTRACTS


def _heads():
    sided_edges = {"TOUCH", "COIN", "COINCIDENT"}
    for first in PARSER_SPEC.table("edge_binary_prefix_ops"):
        yield (first, "EDGE"), "edge"
        if first in sided_edges:
            for side in ("INSIDE", "OUTSIDE"):
                yield (first, side, "EDGE"), "edge"
    for word in PARSER_SPEC.table("not_compound_ops") | {"OUT"}:
        yield ("NOT", word), "negative"
        if word in sided_edges or word in {"IN", "INSIDE", "OUT", "OUTSIDE"}:
            yield ("NOT", word, "EDGE"), "negative"
        if word in sided_edges:
            for side in ("INSIDE", "OUTSIDE"):
                yield ("NOT", word, side, "EDGE"), "negative"
    yield ("NOT", "ANGLE"), "negative"
    for name in SELECTION_CONTRACTS:
        yield tuple(name.split()), "selection"
    for words in (("NOT", "RECTANGLE"), ("ENCLOSE", "RECTANGLE"), ("NOT", "ENCLOSE", "RECTANGLE")):
        yield words, "rectangle"
    for word in ("INSIDE", "OUTSIDE", "OUT"):
        yield (word, "CELL"), "cell"
        yield ("NOT", word, "CELL"), "cell"
    for word in PARSER_SPEC.table("with_secondary_ops"):
        yield ("WITH", word), {"TEXT": "text", "WIDTH": "width", "NEIGHBOR": "neighbor"}.get(word, "with")
    yield ("NOT", "WITH", "NEIGHBOR"), "neighbor"
    yield ("NOT", "WITH", "WIDTH"), "width"
    yield ("NOT", "WITH", "TEXT"), "text"
    yield ("NOT", "WITH", "EDGE"), "with"
    for word in ("CONVEX", "EXPAND"):
        yield (word, "EDGE"), "geometry"
    yield ("NET",), "net_names"
    yield ("NOT", "NET"), "net_names"
    yield ("NET", "AREA"), "primary"  # This longer prefix is not an infix net selection.
    yield ("NET", "INTERACT"), "net"


# The C reference-table check compiles this same vocabulary into the native parser.
HEADS = dict(_heads())


def _index():
    trie = {}
    for words, kind in HEADS.items():
        branch = trie
        for word in words:
            branch = branch.setdefault(word, {})
        branch[None] = kind, words
    return trie


TRIE = _index()
