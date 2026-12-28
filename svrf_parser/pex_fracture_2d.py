"""Conductor fracture and resistance exclusion markers."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span, spelled_name
from .offgrid import layer_type
from .preprocessor_guards import compatible, configuration_rows, coverage
from .tokens import TokenType as T


FRACTURE = ("PEX", "FRACTURE_2D")
IGNORE = ("PEX", "IGNORE", "RESISTANCE", "MARKER")
HEADS = {FRACTURE, IGNORE}
_KEYS = {"VIA", "VIANAME"}


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return (end is not None and p.tokens[end].type == T.IDENT
                and p.tokens[end].value in p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            p.pos = end
            reject_bracket_field(p, "A PEX marker field")
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    end = i + 1
    # Definition lookahead can otherwise join a dangling qualifier to the next row.
    if p.tokens[i].type in {T.IDENT, T.STRING}:
        while p.tokens[end].raw in {":", "::"}:
            if p.tokens[end+1].type not in NAME_PART_TYPES:
                _issue(p, end, "Expected a qualified name")
            end += 2
    return i, end


def _name(p, *, selectors=False, via_name=False):
    i, end = _peek(p)
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or _boundary(p, i) or selectors and head(p, i, _KEYS):
        _issue(p, i, "Expected a via name" if via_name else "Expected a layer name")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        arg = ast.StringLiteral(t.value)
    elif via_name:
        arg = ast.TraceName("".join(token.raw for token in p.tokens[i:end]))
    else:
        name = name_from_span(p.tokens, i, end)
        arg = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    return p._finish_node(arg, i)


def _vianame(p, i):
    p.pos = i + 1
    name = _name(p, selectors=True, via_name=True)
    return p._finish_node(ast.GeometryOption("VIANAME", [name]), i)


def _selector(p):
    i, _ = _peek(p)
    if _boundary(p, i):
        return i, None
    return i, p.tokens[i].value if head(p, i, _KEYS) else "NAME"


def _ignore(p):
    args = []
    i, key = _selector(p)
    while key == "NAME":
        args.append(_name(p))
        i, key = _selector(p)
    if key is None:
        # Without a keyword the last plain name is the marker, not a selector.
        if len(args) < 2:
            _issue(p, i, "Expected a resistance selector and a marker layer")
        return args

    while key == "VIA":
        start = i
        p.pos = i + 1
        pair = [_name(p, selectors=True), _name(p, selectors=True)]
        i, key = _selector(p)
        if key == "VIANAME":
            pair.append(_vianame(p, i))
            i, key = _selector(p)
        args.append(p._finish_node(ast.GeometryOption("VIA", pair), start))
    while key == "VIANAME":
        args.append(_vianame(p, i))
        i, key = _selector(p)
    args.append(_name(p, selectors=True))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = [_name(p), _name(p)] if tuple(words) == FRACTURE else _ignore(p)
    i, _ = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def _check_name(v, arg):
    if isinstance(arg, ast.GeometryOption):
        for child in arg.arguments:
            _check_name(v, child)
    elif not _text(arg):
        v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)


def validate(v, node, scope):
    args = node.arguments
    for arg in args:
        _check_name(v, arg)
    # IGNORE selectors can come from calibration, but its marker is always local.
    for arg in args if tuple(node.keywords) == FRACTURE else args[-1:]:
        if name := _text(arg):
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
            if layer_type(v, scope, arg) in {"edge", "error", "invalid"}:
                v.error("semantic.pex.polygon", "Expected a polygon layer", arg)


def finish(v, statements):
    exported, conductors = {}, {}
    markers = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == ("LVS", "DB", "LAYER"):
            for arg in args:
                exported.setdefault(ascii_name_key(_text(arg)), set()).add(region)
        elif words == IGNORE and _text(args[-1]):
            markers.append((args[-1], region, certain))
        elif words == FRACTURE and certain and _text(args[0]):
            seen = conductors.setdefault(ascii_name_key(_text(args[0])), set())
            if any(compatible(owner, region) for owner in seen):
                v.warning("semantic.pex.duplicate_fracture", "Repeated fracture conductor", args[0])
            seen.add(region)
    for marker, region, certain in markers:
        level = coverage(exported.get(ascii_name_key(_text(marker)), ()), region)
        if level < 2:
            report = v.error if certain and not level else v.warning
            report("semantic.pex.marker_layer", "Expected a marker exported by LVS DB LAYER", marker)
