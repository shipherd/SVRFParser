"""Literal output directory, bracketed selectors and metadata of DFM DATABASE."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import head
from .tokens import TokenType as T

_OPTIONS = {"DIRECTORY", "OVERWRITE", "REVISIONS", "ANNOTATE"}
_SELECTORS = {"CONNECT", "DEVICES", "PINLOC", "NOCONNECT", "ORIGINAL", "ANALYZE",
              "MEASURE", "PROPERTY", "DENSITY", "ALL"}


def _option(p):
    i = p._next_non_newline_index()
    if (head(p, i, _OPTIONS) and p._compact_field_end(i, path=True) == i+1
            and not (i != p.pos and p._segmenter.starts_infix_line(i))):
        return p.tokens[i].value
    return None


def _require(p, symbol, label):
    if not p._take_field_token(T.SYMBOL, symbol):
        p._field_error(label + " requires " + symbol)


def _selection(p, start):
    options = []
    while not p._take_field_token(T.SYMBOL, "]"):
        i = p._next_non_newline_index()
        if not head(p, i, _SELECTORS):
            p._field_error("Expected a DFM DATABASE selector or ]", i)
        word = p.tokens[i].value
        p.pos = i+1
        args = []
        lad = p._next_non_newline_index()
        if word in {"DEVICES", "ALL"} and p._take_field_token(T.IDENT, "LAD"):
            args.append(p._finish_node(ast.GeometryOption("LAD", []), lad))
        options.append(p._finish_node(ast.GeometryOption(word, args), i))
    return p._finish_node(ast.DatabaseSelection(options), start)


def _invalid_annotation(p, first, at, message):
    end = first
    while True:
        t = p.tokens[end]
        if t.raw == "]":
            end += 1
            break
        if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
                or end != first and (p._field_definition(end) or
                    p.tokens[end-1].type == T.NEWLINE and p._field_starts_statement(end))):
            if p.tokens[first-1].type == T.NEWLINE and p._field_definition(first):
                end = first
            break
        end += 1
    t = p.tokens[at]
    p.pos = end
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=p._next_non_newline_index(end))


def annotation_field(p, start):
    _require(p, "[", "ANNOTATE")
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if t.type == T.STRING:
        end, name = i+1, t.value
    elif t.type in {T.IDENT, T.NUMBER} or t.raw in {"$", "/", ".", "~", "\\", "%", "*", "?"}:
        end = p._compact_field_end(i, path=True)
        name = "".join(token.raw for token in p.tokens[i:end])
    else:
        _invalid_annotation(p, i, i, "ANNOTATE requires a name")
    eq = p._next_non_newline_index(end)
    if p.tokens[eq].raw != "=":
        _invalid_annotation(p, i, eq, "ANNOTATE requires =")
    v = p._next_non_newline_index(eq+1)
    if p.tokens[v].type != T.STRING:
        _invalid_annotation(p, i, v, "ANNOTATE requires a quoted value")
    name = p._finish_node(ast.StringLiteral(name), i, end)
    p.pos = v+1
    value = p._finish_node(ast.StringLiteral(p.tokens[v].value), v)
    if not p._take_field_token(T.SYMBOL, "]"):
        _invalid_annotation(p, i, p._next_non_newline_index(), "ANNOTATE requires ]")
    return p._finish_node(ast.DatabaseAnnotation(name, value), start)


def parse(p, end):
    start = p._cur()
    p.pos = end
    args = []
    if _option(p) == "DIRECTORY":
        p._take_field_token(T.IDENT, "DIRECTORY")
        args.append("DIRECTORY")
    i = p._next_non_newline_index()
    path = None if _option(p) else p._literal_field(path=True)
    if path is None:
        p._field_error("DFM DATABASE requires an output directory", i)
    args.append(p._finish_node(ast.StringLiteral(str(path)), i))
    if _option(p) == "OVERWRITE":
        p._take_field_token(T.IDENT, "OVERWRITE")
        args.append("OVERWRITE")
        if _option(p) == "REVISIONS":
            p._take_field_token(T.IDENT, "REVISIONS")
            args.append("REVISIONS")
    i = p._next_non_newline_index()
    if p._take_field_token(T.SYMBOL, "["):
        args.append(_selection(p, i))
    while _option(p) == "ANNOTATE":
        i = p._next_non_newline_index()
        p.pos = i+1
        args.append(annotation_field(p, i))
    if _option(p) or p.tokens[p._next_non_newline_index()].raw == "[":
        p._field_error("Unexpected or misplaced DFM DATABASE option")
    return ast.Directive(["DFM", "DATABASE"], args, **p._loc(start))


def validate(v, n):
    for group in n.arguments:
        if not isinstance(group, ast.DatabaseSelection):
            continue
        seen = set()
        for option in group.options:
            key = option.kind
            if key in seen:
                v.error("semantic.database.selector", "Repeated DFM DATABASE selector", option)
            elif ((key == "NOCONNECT" and seen & {"CONNECT", "DEVICES", "PINLOC"}) or
                  (key in {"CONNECT", "DEVICES", "PINLOC"} and "NOCONNECT" in seen)):
                v.error("semantic.database.selector", "Incompatible DFM DATABASE connectivity selectors", option)
            seen.add(key)
