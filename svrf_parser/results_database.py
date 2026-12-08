"""Global results destinations and their family-specific output options."""

from . import ast
from .directive_contract import DIRECTIVE_CONTRACT_REGISTRY
from .measurement_fields import head, no_extra_field
from .tokens import TokenType as T

OUTPUT = ("DRC", "RESULTS", "DATABASE")
ERC_OUTPUT = ("ERC", "RESULTS", "DATABASE")
_ERC_FLAGS = DIRECTIVE_CONTRACT_REGISTRY.get(ERC_OUTPUT).value_sets
_ERC_ORDER = {**dict.fromkeys(_ERC_FLAGS["formats"], 1), **dict.fromkeys(_ERC_FLAGS["final_modes"], 2)}
LIBNAME = (*OUTPUT, "LIBNAME")
PRECISION = (*OUTPUT, "PRECISION")
HEADS = {OUTPUT, LIBNAME, ERC_OUTPUT}
FORMATS = {"ASCII", "GDS", "GDSII", "GDS2", "OASIS"}
MODES = {"USER", "USER MERGED", "PSEUDO", "TOP", "COMBINE"}
_OPTIONS = FORMATS | MODES | {"INDEX", "NOVIEW", "PREFIX", "APPEND", "CBLOCK", "NOCBLOCK",
                            "STRICT", "NOSTRICT", "AUTOMAP", "SNAPREDUCE", "BEST_SPEED", "BEST_COMPRESSION"}


def compact_path(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.NUMBER}:
        return False
    nxt = p.tokens[i+1]
    return (nxt.offset == t.end_offset and
            (nxt.raw in {"/", "\\"} or t.type == T.NUMBER and (nxt.type == T.IDENT or nxt.raw == ".")))


def destination(p, words, end, *, path=True, include=False, following_option=None):
    start = p._cur()
    p.pos = end
    node = ast.Directive(keywords=words, arguments=[], **p._loc(start))
    i = p._next_non_newline_index()
    if not compact_path(p, i) and (p._field_starts_statement(i) or
            p._segmenter.starts_infix_line(i) and not (following_option and following_option(p, i+1))):
        if include:
            p._attach_embedded_include_continuation(node)
        return node
    dest = p._located_literal_field(path=path)
    if dest is not None:
        node.arguments.append(dest)
    return node


def parse(p, words, end):
    name = tuple(words)
    named = name == LIBNAME
    node = destination(p, words, end, path=not named, include=name == OUTPUT)
    if not node.arguments or isinstance(node.arguments[0], ast.Include):
        return node
    if not named:
        while head(p, i := p._next_non_newline_index(), _OPTIONS):
            key = p.tokens[i].value
            p.pos = i + 1
            values = []
            if key in {"APPEND", "PREFIX"}:
                values.append(p._located_literal_field(path=False, required=key + " requires a string"))
            elif key == "INDEX" and p._take_field_token(T.IDENT, "NOVIEW"):
                key += " NOVIEW"
            elif key == "CBLOCK":
                for tail in ("BEST_SPEED", "BEST_COMPRESSION"):
                    if p._take_field_token(T.IDENT, tail):
                        key += " " + tail
                        break
            elif key == "USER" and p._take_field_token(T.IDENT, "MERGED"):
                key += " MERGED"
            node.arguments.append(p._finish_node(ast.GeometryOption(key, values), i))
    no_extra_field(p, " ".join(words))
    return node


def format_kind(word):
    return "GDS" if word in {"GDS", "GDSII", "GDS2"} else word


def ordered_flags(v, fields, positions, message):
    last = 0
    for field in fields:
        position = positions.get(field.kind, 0)
        if position <= last:
            v.error("semantic.directive.invalid_value", message, field)
            return
        last = position


def validate_precision(v, node, scope):
    args = node.arguments
    if len(args) not in (1, 2):
        v.error("semantic.directive.argument_shape", "DRC RESULTS DATABASE PRECISION expects one numeric value or two integer values", node)
    elif not all(v._matches_numeric_argument(a, scope, positive=True, integer=len(args) == 2) for a in args):
        message = ("DRC RESULTS DATABASE PRECISION expects a positive numeric value or numeric variable" if len(args) == 1
                   else "DRC RESULTS DATABASE PRECISION expects two positive integers or numeric variables")
        v.error("semantic.directive.invalid_value", message, node)


def validate(v, node):
    args = node.arguments
    named = tuple(node.keywords) == LIBNAME
    if not args:
        code = "argument_shape" if named else "missing_argument"
        v.error("semantic.directive." + code, "Expected a library name" if named else "Expected a results database filename", node)
        return
    if isinstance(args[0], ast.Include):
        return
    if not args[0].value:
        v.error("semantic.directive.invalid_value", "Expected a nonempty library name or output filename", args[0])
    if named:
        return
    if tuple(node.keywords) == ERC_OUTPUT:
        ordered_flags(v, args[1:], _ERC_ORDER,
                      "Expected optional ASCII followed by either PSEUDO or TOP")
        return
    seen = {}
    for f in args[1:]:
        k = f.kind
        role = ("format" if k in FORMATS else "mode" if k in MODES else "index" if k.startswith("INDEX") else
                "compression" if k.startswith("CBLOCK") or k == "NOCBLOCK" else "strict" if k in {"STRICT", "NOSTRICT"} else k)
        if role in seen or k in {"NOVIEW", "BEST_SPEED", "BEST_COMPRESSION"}:
            v.error("semantic.directive.invalid_value", "Unexpected or repeated results database option", f)
            return
        seen[role] = k
    fmt = format_kind(seen.get("format", "ASCII"))
    pipe = args[0].value.upper().startswith("PIPE ")
    if (fmt != "OASIS" and seen.keys() & {"index", "compression", "strict"} or
            fmt == "ASCII" and (pipe or seen.keys() & {"APPEND", "PREFIX"}) or
            pipe and fmt == "OASIS" and (seen.get("compression", "").startswith("CBLOCK") or seen.get("strict") == "STRICT")):
        v.error("semantic.directive.invalid_value", "Incompatible results database format and options", node)
