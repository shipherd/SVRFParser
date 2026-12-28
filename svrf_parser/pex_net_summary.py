"""Net summary reports: literal selections, a scalar scale and column modes."""

from . import ast, directive_scalars
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .layout_inputs import PRIMARY
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_netlist_files import _missing_env_name, _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEADS = {("PEX", "REPORT", "NETSUMMARY")}
_SIDES = {"LAYOUT", "SOURCE"}
_COLUMNS = {"BASIC", "ADVANCED"}
_RANK = {"FULL": 1, "LOCAL": 1, "ALL": 1, "DETAIL": 2, "SUMMARY": 2,
         "LAYOUT": 3, "SOURCE": 3, "NETFILE": 3, "CELL": 4, "SCALE": 5, "COLUMNS": 6}
_KEYS = _RANK.keys() | _COLUMNS
_SHAPE = "semantic.directive.argument_shape"
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i, *, path=False):
    if p.tokens[i].type in NAME_PART_TYPES:
        if path:
            end = p._compact_field_end(i, path=True)
            if end > i + 1:
                # A quoted component can finish a definition beyond the compact path.
                return p._field_definition(i) and p.tokens[_name_end(p, i)].raw not in {":", "::"}
        elif p.tokens[_name_end(p, i)].raw in {":", "::"}:
            return False
    if head(p, i, _SIDES):
        # A complete input command takes precedence, but its second word
        # may instead be the namespace of the first selected net.
        hit = match_tokens(p.tokens, i)
        return (hit is not None and p.tokens[hit[1]].raw not in {":", "::"}
                and not p._field_definition(hit[1]-1)) or next_field_infix(p, i)
    if directive_scalars.boundary(p, i, field=True):
        return True
    # A complete prefix selection leaves the preceding report field intact.
    if p.tokens[i].type in NAME_PART_TYPES:
        op = atom_end(p, i)
        if op is not None and head(p, op, {"NET", "WITH"}):
            kind, _, end = p._segmenter.expression_head(op)
            if kind == "width":
                return p.tokens[p._next_non_newline_index(end)].raw in p._segmenter.config.comparison_symbols
            if kind == "net_names":
                return not _prefix_operation(p, op)
    return False


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _filename(p, i):
    t = p.tokens[i]
    if t.type == T.STRING:
        if not closed_string(t.raw):
            _issue(p, i, "Unterminated filename")
    else:
        end = p._compact_field_end(i, path=True)
        if p.tokens[end-1].raw in {":", "::"}:
            _issue(p, end-1, "Incomplete filename")
        if end == i+1 and head(p, i, _KEYS):
            _issue(p, i, "Expected a filename")
    value = p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a filename")
    item = ast.StringLiteral(str(value)) if t.type == T.STRING else ast.TraceName(value)
    return p._finish_node(item, i)


def _checked_end(p, i):
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name")
    return end


def _name(p, i):
    if p.tokens[i].type not in NAME_PART_TYPES:
        _issue(p, i, "Expected a net or cell name")
    end = _checked_end(p, i)
    p.pos = end
    if end == i+1 and p.tokens[i].type == T.STRING:
        item = ast.StringLiteral(p.tokens[i].value)
    else:
        item = ast.TraceName("".join(t.raw for t in p.tokens[i:end]))
    return p._finish_node(item, i)


def _reserved(p, i):
    # Check every operand, not just the first one after SCALE.
    if p.tokens[i].type in NAME_PART_TYPES:
        _checked_end(p, i)
    elif p.tokens[i].raw == "(" and atom_end(p, i) is None:
        _issue(p, i, "Incomplete scale expression")
    if head(p, i, _KEYS):
        _issue(p, p._next_non_newline_index(), "SCALE requires a numeric value")
    return directive_scalars.reserved(p, i)


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i + 1
    values = []
    j = p._next_non_newline_index()
    if key in _SIDES or key == "CELL":
        while not _boundary(p, j) and not head(p, j, _KEYS):
            values.append(_name(p, j))
            if key == "CELL":
                break
            j = p._next_non_newline_index()
    elif key == "NETFILE":
        if not _boundary(p, j, path=True) and not (
                head(p, j, _KEYS) and p._compact_field_end(j, path=True) == j+1):
            values.append(_filename(p, j))
    elif key == "SCALE":
        j = directive_scalars.peek(p)
        if not _boundary(p, j) and not head(p, j, _KEYS):
            values.append(directive_scalars.read(p, j, key, "a numeric value", _reserved))
    elif key == "COLUMNS" and not _boundary(p, j):
        if p.tokens[j].type != T.IDENT or head(p, j, _RANK) or p._compact_field_end(j, path=True) != j+1:
            _issue(p, j, "Expected BASIC or ADVANCED")
        p.pos = j + 1
        values.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    if _boundary(p, i, path=True):
        return node
    node.arguments.append(_filename(p, i))
    previous = 0
    while not _boundary(p, i := p._next_non_newline_index()):
        if not head(p, i, _RANK):
            _issue(p, i, "Unexpected field in PEX REPORT NETSUMMARY")
        rank = _RANK[p.tokens[i].value]
        if rank <= previous:
            _issue(p, i, "Repeated or out-of-order net summary option")
        previous = rank
        node.arguments.append(_option(p, i))
    return node


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption) and arg.arguments:
            for value in arg.arguments:
                yield ("scalar" if arg.kind == "SCALE" else "literal"), value
        else:
            yield "literal", arg


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def _validate_path(v, arg):
    path = _text(arg)
    if not path or _missing_env_name(path):
        v.error(_INVALID, "Expected a nonempty filename with valid environment references", arg)


def validate(v, node, scope):
    if not node.arguments:
        v.error(_SHAPE, "Expected a net summary filename", node)
        return
    _validate_path(v, node.arguments[0])
    for opt in node.arguments[1:]:
        if opt.kind == "COLUMNS":
            mode = opt.arguments[0] if opt.arguments else opt
            if mode.kind not in _COLUMNS:
                v.error(_INVALID, "COLUMNS expects BASIC or ADVANCED", mode)
        elif not opt.arguments:
            if _RANK[opt.kind] >= 3:
                v.error(_SHAPE, "Missing argument after " + opt.kind, opt)
        elif opt.kind == "NETFILE":
            _validate_path(v, opt.arguments[0])
        elif opt.kind == "SCALE":
            value, = opt.arguments
            v._validate_value(value, scope, context="scalar")
            lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
            constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        else:
            for arg in opt.arguments:
                name = _text(arg)
                if not name or "*" in name or "?" in name:
                    v.error(_INVALID, "Expected a nonempty name without wildcards", arg)


def finish(v, statements):
    wild, possible, defaults = set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words = tuple(node.keywords)
        if (words == PRIMARY and isinstance(node.arguments[0], (ast.StringLiteral, ast.TraceName))
                and "*" in _text(node.arguments[0])):
            (wild if certain else possible).add(region)
        elif words in HEADS and not any(opt.kind == "CELL" for opt in node.arguments[1:]):
            defaults.append((node, region, certain))
    for node, region, certain in defaults:
        level = coverage(wild, region)
        if level or coverage(possible, region):
            (v.error if certain and level == 2 else v.warning)(
                "semantic.pex.netsummary_primary", "Cannot default CELL to a wildcard LAYOUT PRIMARY", node)
