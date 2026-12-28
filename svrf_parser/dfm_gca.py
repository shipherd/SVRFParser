"""Geometric critical areas, with a single defect radius per operation."""

from . import ast, dfm_random, measurement_fields as fields
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .tokens import TokenType as T


_MODES = {"OPEN", "SHORT"}
# Stop variadic layer lists before CAF-only options too.
_HEADS = _MODES | {"SPEC", "EXCLUDING", "R", "D", "INSIDE", "METRIC", "EXCLUDE",
                   "POLYGONAL", "PORTSLAYER", "GROUPED", "WINDOW", "NUMWIN", "RESULT", "HIERARCHICAL"}
_COMMON = {"D", "INSIDE", "METRIC"}
_BY_MODE = {"SHORT": {"EXCLUDE", "POLYGONAL"}, "OPEN": {"PORTSLAYER"}}


def _layers(p, owner, label):
    layers = [fields.argument(p, _HEADS, owner, label, layer=True, keep_next=True)]
    while not fields.next_field_infix(p, p._next_non_newline_index(), _HEADS):
        layer = fields.argument(p, _HEADS, owner, label, layer=True, optional=True, keep_next=True)
        if layer is None:
            break
        layers.append(layer)
    return layers


def _mode(p, op_name):
    i = p._next_non_newline_index()
    if fields.head(p, i, {"SPEC"}):
        p.pos = i+1
        names = [dfm_random._name(p, "a specification name", {"R"}),
                 dfm_random._name(p, "a fault name", {"R"})]
        return [], "SPEC", p._finish_node(ast.DfmClause(["SPEC"], names), i)

    layers = _layers(p, op_name, "an input layer")
    i = p._next_non_newline_index()
    if not fields.head(p, i, _MODES) or fields.keep_infix_line(p, i, op_name):
        p._field_error(op_name + " requires OPEN or SHORT", i)
    mode = p.tokens[i].value
    p.pos = i+1
    if p._take_field_token(T.IDENT, "EXCLUDING"):
        other = "SHORT" if mode == "OPEN" else "OPEN"
        fields.phrase(p, (other,), "EXCLUDING")
        mode += " EXCLUDING " + other
    return layers, mode, p._finish_node(ast.GeometryOption(mode, []), i)


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i+1
    args = []
    if key in {"R", "D"}:
        args.append(fields.argument(p, _HEADS, key, "a numeric value", numeric=True, keep_next=True))
    elif key == "INSIDE":
        fields.phrase(p, ("OF",), key)
        if p._take_field_token(T.IDENT, "EXTENT"):
            key = "INSIDE OF EXTENT"
        elif p._take_field_token(T.IDENT, "LAYER"):
            key = "INSIDE OF LAYER"
            args = _layers(p, key, "an extent layer")
        else:
            key = "INSIDE OF"
            args = fields.window_coordinates(p, _HEADS)
    elif key == "METRIC":
        j = p._next_non_newline_index()
        if not fields.head(p, j, {"SQUARE", "OCTAGONAL"}):
            p._field_error("METRIC requires OCTAGONAL or SQUARE", j)
        p.pos = j+1
        key += " " + p.tokens[j].value
    elif key == "EXCLUDE":
        fields.phrase(p, ("FAULTS", "BETWEEN"), key)
        key = "EXCLUDE FAULTS BETWEEN"
        args = [dfm_random._name(p, "an exclusion layer", _HEADS, layer=True),
                dfm_random._symbol(p, "&"),
                dfm_random._name(p, "an exclusion layer", _HEADS, layer=True)]
    elif key == "PORTSLAYER":
        args.append(fields.argument(p, _HEADS, key, "a port layer", layer=True, keep_next=True))
        j = p._next_non_newline_index()
        if fields.head(p, j, {"GROUPED"}) and not fields.keep_infix_line(p, j, key):
            p.pos = j+1
            fields.phrase(p, ("BY",), "GROUPED")
            group = fields.argument(p, _HEADS, "GROUPED BY", "a group layer", layer=True, keep_next=True)
            args.append(p._finish_node(ast.GeometryOption("GROUPED BY", [group]), j))
    return p._finish_node(ast.GeometryOption(key, args), i)


def parse(p, loc, op_name) -> ast.DRCOp:
    try:
        layers, mode, first = _mode(p, op_name)
        i = p._next_non_newline_index()
        if not fields.head(p, i, {"R"}) or fields.keep_infix_line(p, i, op_name):
            p._field_error(op_name + " requires R and a defect radius", i)
        options = [first, _option(p, i)]
        allowed = _COMMON | _BY_MODE.get(mode, set())
        while fields.head(p, i := p._next_non_newline_index(), _HEADS):
            key = p.tokens[i].value
            if fields.keep_infix_line(p, i, op_name):
                break
            # INSIDE may instead be the next infix operator; EXCLUDE can start a directive.
            if key == "INSIDE" and not fields.head(p, p._next_non_newline_index(i+1), {"OF"}):
                break
            if key == "EXCLUDE" and match_tokens(p.tokens, i):
                break
            if key not in allowed:
                p._field_error("Unexpected or repeated " + op_name + " option " + key, i)
            options.append(_option(p, i))
            if key not in {"EXCLUDE", "PORTSLAYER"}:
                allowed.remove(key)
        fields.no_extra_field(p, op_name)
        return ast.DRCOp(op_name, layers, [], options, **loc)
    except ParseError as error:
        fields.recover_field_row(p, error)
        raise
