"""Point-to-point report requests, not the contents of their input files."""

from . import ast, pex_netlist
from .exceptions import ParseError
from .measurement_fields import atom_end, head
from .name_syntax import NAME_PART_TYPES
from .pex_netlist_files import _boundary as _file_boundary, _missing_env_name
from .preprocessor_guards import configuration_rows, coverage_excluding
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "REPORT", "POINT2POINT")}
_UNITS = {"UNIT_LENGTH", "DBU"}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES"}
_KEYS = _UNITS | _NAMES | {"CALIBREVIEW", "SAMEPORT"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i, *, field=False):
    if p.tokens[i].type in NAME_PART_TYPES:
        stop = p._compact_field_end(i, path=True)
        # A dangling qualifier cannot borrow a definition from the next line.
        if p.tokens[stop-1].raw in {":", "::"} and not (
                p.tokens[stop].type == T.STRING and p.tokens[stop-1].end_offset == p.tokens[stop].offset):
            return False
        if p._field_definition(i) or (p.tokens[i].type == T.IDENT and stop == i+1 and p._field_starts_statement(i)):
            return True
        op = atom_end(p, i)
        if op is not None and p.tokens[op].type == T.IDENT:
            # The next field may itself be a compact path starting with an operator.
            if p._compact_field_end(op, path=True) != op+1:
                return False
            if head(p, op, {"AND"}):
                # Counted AND takes just one layer, even with a wrapped comparison.
                end = atom_end(p, p._next_non_newline_index(op+1))
                if (end is not None and
                        p.tokens[p._next_non_newline_index(end)].raw in p._segmenter.config.comparison_symbols):
                    return False
    return _file_boundary(p, i, filename=field)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end, field=True):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _key(p, i):
    # Only a complete word is reserved, not the prefix of a compact filename.
    if head(p, i, _KEYS) and p._compact_field_end(i, path=True) == i + 1:
        return p.tokens[i].value
    return None


def _filename(p, i):
    t = p.tokens[i]
    if t.type == T.STRING:
        if not closed_string(t.raw):
            _issue(p, i, "Unterminated report filename")
    else:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete report filename")
    value = p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a report filename")
    name = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(name, i)


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i + 1
    values = []
    if key == "SAMEPORT":
        j = p._next_non_newline_index()
        if not _boundary(p, j, field=True):
            # Keep an unrecognized choice for a diagnostic at the value itself.
            if p.tokens[j].type != T.IDENT or p._compact_field_end(j, path=True) != j + 1 or _key(p, j):
                _issue(p, j, "Expected OPEN or SHORT after SAMEPORT")
            p.pos = j + 1
            values.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if _key(p, i) in _UNITS and not _boundary(p, i, field=True):
        args.append(_option(p, i))
        i = p._next_non_newline_index()
    if _boundary(p, i, field=True):
        return ast.Directive(words, args, **p._loc(start))
    if _key(p, i):
        _issue(p, i, "Expected a point input filename")
    args.append(_filename(p, i))
    i = p._next_non_newline_index()
    if not _key(p, i) and not _boundary(p, i, field=True):
        args.append(_filename(p, i))
        i = p._next_non_newline_index()
    for choices in (_NAMES, {"CALIBREVIEW"}, {"SAMEPORT"}):
        if _key(p, i) in choices and not _boundary(p, i, field=True):
            args.append(_option(p, i))
            i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in PEX REPORT POINT2POINT")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    if all(isinstance(arg, ast.GeometryOption) for arg in node.arguments):
        v.error("semantic.directive.argument_shape", "Expected a point input filename", node)
        return
    source = False
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            path = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
            if not path:
                v.error(_INVALID, "Expected a nonempty report filename", arg)
            elif _missing_env_name(path):
                v.error(_INVALID, "Expected an environment variable name in report filename", arg)
        elif arg.kind == "SOURCENAMES":
            source = True
        elif arg.kind == "CALIBREVIEW" and not source:
            v.error(_INVALID, "CALIBREVIEW requires SOURCENAMES", arg)
        elif arg.kind == "SAMEPORT":
            choice = arg.arguments[0] if arg.arguments else arg
            if choice.kind not in {"OPEN", "SHORT"}:
                v.error(_INVALID, "SAMEPORT expects OPEN or SHORT", choice)


def finish(v, statements):
    outputs, views, requests = set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in HEADS:
            for prev, opt in zip(args, args[1:]):
                if (isinstance(opt, ast.GeometryOption) and opt.kind == "CALIBREVIEW"
                        and isinstance(prev, ast.GeometryOption) and prev.kind == "SOURCENAMES"):
                    requests.append((opt, region, certain))
        elif words == pex_netlist.NETLIST and certain and isinstance(args[0], ast.AstNode):
            # Legacy outputs have a model before the filename.
            fmt = args[2 if isinstance(args[0], ast.GeometryOption) else 1]
            outputs.add(region)
            if fmt.kind == "CALIBREVIEW":
                views.add(region)

    for site, region, certain in requests:
        if level := coverage_excluding(outputs, views, region):
            (v.error if certain and level == 2 else v.warning)(
                "semantic.pex.point2point_format", "CALIBREVIEW requires CalibreView netlist output", site)
