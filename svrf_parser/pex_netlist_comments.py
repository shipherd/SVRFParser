"""PEX netlist header comments and simple output requests."""

from . import ast
from .exceptions import ParseError
from .layout_inputs import _input_name_end
from .measurement_fields import head, next_field_infix, reject_bracket_field
from .pex_netlist_files import _boundary as _file_boundary
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

COMMENT = ("PEX", "NETLIST", "COMMENT")
SIMPLE = ("PEX", "NETLIST", "SIMPLE")
HEADS = {COMMENT, SIMPLE}
_FORMATS = {"CALIBREVIEW", "DSPF", "ELDO", "HSPICE", "SPECTRE"}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES"}
_KEYS = _FORMATS | _NAMES | {"SEPARATOR", "LOCATION", "DBU", "RCNAMED"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _bad(p, i, message, boundary=_boundary):
    # Leave even a same-line declaration or operation to the statement parser.
    t = p.tokens[i]
    if t.raw == "[":
        p.pos = i
        reject_bracket_field(p, "PEX NETLIST")
    end = i
    while p.tokens[end].type != T.NEWLINE and not boundary(p, end):
        end += 1
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i, keys):
    if (head(p, i, keys) and p._compact_field_end(i, path=True) == i + 1
            and not next_field_infix(p, i)):
        return p.tokens[i].value
    return None


def _quoted(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type != T.STRING or _file_boundary(p, i, filename=True):
        return None
    if not closed_string(p.tokens[i].raw):
        _bad(p, i, "Unterminated PEX NETLIST COMMENT string", _file_boundary)
    p.pos = i + 1
    return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)


def _comment(p):
    text = _quoted(p)
    args = [text] if text else []
    i = p._next_non_newline_index()
    if _key(p, i, {"FILE"}) and not _file_boundary(p, i):
        p.pos = i + 1
        files = []
        while (filename := _quoted(p)) is not None:
            files.append(filename)
        if not files:
            _bad(p, p._next_non_newline_index(), "Expected a quoted filename after FILE", _file_boundary)
        args.append(p._finish_node(ast.GeometryOption("FILE", files), i))
    elif not args:
        _bad(p, i, "Expected a quoted comment or FILE", _file_boundary)
    return args


def _name(p, label):
    i = p._next_non_newline_index()
    end = _input_name_end(p, i, True)
    t = p.tokens[i]
    if end is None or next_field_infix(p, i) or end == i + 1 and (_key(p, i, _KEYS) or _boundary(p, i)):
        _bad(p, i, "Expected " + label)
    p.pos = end
    if t.type == T.STRING:
        return p._finish_node(ast.StringLiteral(t.value), i)
    return p._finish_node(ast.TraceName("".join(tok.raw for tok in p.tokens[i:end])), i)


def _scale(p):
    # GeometryOption prints signed negative numbers in parentheses.
    grouped = p._take_field_token(T.SYMBOL, "(")
    i = p._next_non_newline_index()
    t = p.tokens[i]
    j = p._next_non_newline_index(i + 1) if t.raw in {"+", "-"} else i
    if p.tokens[j].type == T.NUMBER and not _boundary(p, j):
        x = p.tokens[j].value
        p.pos = j + 1
        value = ast.NumberLiteral(-x if t.raw == "-" else x)
    elif not grouped and t.type == T.IDENT and not _boundary(p, i):
        p.pos = i
        value = ast.LayerRef(p._parse_name())
    else:
        _bad(p, i, "Expected a netlist scale or naming choice")
    scale = p._finish_node(value, i)
    if grouped and not p._take_field_token(T.SYMBOL, ")"):
        _bad(p, p._next_non_newline_index(), "Expected ')' after the netlist scale")
    return scale


def _simple(p):
    args = [_name(p, "a netlist filename")]
    i = p._next_non_newline_index()
    fmt = _key(p, i, _FORMATS)
    if not fmt:
        _bad(p, i, "Expected a simple netlist format")
    p.pos = i + 1
    fields = [] if _key(p, p._next_non_newline_index(), _KEYS) else [_scale(p)]
    args.append(p._finish_node(ast.GeometryOption(fmt, fields), i))
    for choices in (_NAMES, {"SEPARATOR"}, {"LOCATION"}, {"RCNAMED"}):
        i = p._next_non_newline_index()
        key = _key(p, i, choices)
        if not key:
            if choices is _NAMES:
                _bad(p, i, "Expected LAYOUTNAMES or SOURCENAMES")
            continue
        p.pos = i + 1
        fields = []
        if key == "SEPARATOR":
            fields.append(_name(p, "a separator name"))
        elif key == "LOCATION":
            j = p._next_non_newline_index()
            if _key(p, j, {"DBU"}):
                p.pos = j + 1
                key = "LOCATION DBU"
        args.append(p._finish_node(ast.GeometryOption(key, fields), i))
    return args


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    comment = tuple(words) == COMMENT
    args = _comment(p) if comment else _simple(p)
    boundary = _file_boundary if comment else _boundary
    i = p._next_non_newline_index()
    if not boundary(p, i):
        _bad(p, i, "Unexpected field after " + " ".join(words), boundary)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    args = node.arguments
    for arg in args:
        for value in arg.arguments if isinstance(arg, ast.GeometryOption) else (arg,):
            if isinstance(value, ast.StringLiteral) and not value.value:
                v.error(_INVALID, "Expected a nonempty string", value)
    if tuple(node.keywords) == COMMENT:
        return
    fmt = args[1]
    if fmt.arguments:
        scale, = fmt.arguments
        v._validate_value(scale, scope, context="scalar")
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(scale, lookup=lookup, on_error=v.error)
        if x is not None and x <= 0:
            v.error(_INVALID, "Expected a positive netlist scale", scale)
    for opt in args[3:]:
        if opt.kind == "LOCATION DBU" and fmt.kind != "DSPF":
            v.error(_INVALID, "LOCATION DBU requires DSPF", opt)
        if opt.kind == "RCNAMED" and fmt.kind != "HSPICE":
            v.error(_INVALID, "RCNAMED requires HSPICE", opt)


def check_comments(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != COMMENT:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.pex_netlist.duplicate_comment", "PEX NETLIST COMMENT may appear only once", node)
        seen.add(region)
