"""Via capacitance and resistance reduction options."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, name_from_span, spelled_name
from .numeric_expression import integral_operand
from .offgrid import layer_type
from .pex_net_selectors import _name_end
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


CAPACITANCE = ("PEX", "REDUCE", "VIA", "CAPACITANCE")
RESISTANCE = ("PEX", "REDUCE", "VIA", "RESISTANCE")
HEADS = {CAPACITANCE, RESISTANCE}
_MODES = {"STANDARD", "FLEXIBLE", "OFF"}
_SCALARS = {"COUNT", "DISTANCE", "MINSTEP"}
_SUPPLIES = {"POWERNETS": ("LVS", "POWER", "NAME"), "GROUNDNETS": ("LVS", "GROUND", "NAME")}
_KEYS = _MODES | _SCALARS | _SUPPLIES.keys() | {"BY"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i, *, operand=False):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES and p.tokens[_name_end(p, i)].raw in {":", "::"}:
        return False
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i)):
        return True
    if t.raw == "(":
        op = atom_end(p, i)
        if op is None or not head(p, op, p._segmenter.config.infix_words):
            return False
    elif next_field_infix(p, i):
        op = atom_end(p, i)
    else:
        return False
    # Distinguish a field before a prefix operation (AND A B) from a new infix statement.
    if operand and p._field_starts_statement(op):
        right = atom_end(p, p._next_non_newline_index(op+1))
        if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _recovery_end(p, end):
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif head(p, end, {"BY"}) and head(p, j := p._next_non_newline_index(end+1), {"NET"}):
            end = j
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end+1)
    return end


def _issue(p, i, message):
    end = _recovery_end(p, i)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _checked_end(p, i):
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    return end


def _name(p, i, *, net=False):
    t = p.tokens[i]
    if (t.type not in NAME_PART_TYPES or not net and t.type == T.NUMBER
            or head(p, i, _KEYS) or _boundary(p, i, operand=net)):
        _issue(p, i, "Expected a net name" if net else "Expected a layer name")
    end = _checked_end(p, i)
    for j in range(i, end, 2):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _issue(p, j, "Unterminated name")
        if net and part.type == T.IDENT and "?" in part.raw:
            _issue(p, j, "Quote wildcard net names")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        item = ast.StringLiteral(t.value)
    elif net:
        item = ast.TraceName("".join(token.raw for token in p.tokens[i:end]))
    else:
        name = name_from_span(p.tokens, i, end)
        item = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    return p._finish_node(item, i)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i, operand=True)


def _scalar(p, key):
    i = p._next_non_newline_index()
    if p.tokens[i].type in NAME_PART_TYPES:
        _checked_end(p, i)
    end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value")
    quoted = False
    for j in range(i+1, end):
        quoted |= p.tokens[j].type == T.STRING
        if p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}:
            _checked_end(p, j)
            if _reserved(p, j):
                _issue(p, i, key + " requires a numeric value")
    try:
        value = argument(p, _KEYS, key, "a numeric value", numeric=True)
    except ParseError as error:
        # A malformed group owns the remaining options, not the next statement.
        error.recovery_end = error.recovery_limit = _recovery_end(p, p._next_non_newline_index(end))
        raise
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ":" in ref.name and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _option(p, i):
    key = p.tokens[i].value
    p.pos = i + 1
    values = []
    if key in _SCALARS:
        values.append(_scalar(p, key))
    elif key == "BY":
        j = p._next_non_newline_index()
        if not head(p, j, {"NET"}) or next_field_infix(p, j):
            _issue(p, j, "Expected NET after BY")
        p.pos = j + 1
        key = "BY NET"
        while not _boundary(p, j := p._next_non_newline_index(), operand=True):
            values.append(_name(p, j, net=True))
        if not values:
            _issue(p, j, "Expected a net name after BY NET")
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    resistance = tuple(words) == RESISTANCE
    args = []
    i = p._next_non_newline_index()
    if not head(p, i, _KEYS) and not _boundary(p, i):
        args.append(_name(p, i))
        args.append(_name(p, p._next_non_newline_index()))
        i = p._next_non_newline_index()
    if (not head(p, i, _MODES) or not resistance and p.tokens[i].value == "FLEXIBLE"
            or _boundary(p, i, operand=True)):
        _issue(p, i, "Expected a reduction mode in " + " ".join(words))
    mode = p.tokens[i].value
    args.append(_option(p, i))
    options = ()
    if mode == "STANDARD":
        options = ("COUNT", "DISTANCE") if resistance else ("DISTANCE",)
    elif mode == "FLEXIBLE":
        options = ("DISTANCE", "MINSTEP")
    if resistance:
        options += ("POWERNETS", "GROUNDNETS", "BY")
    i = p._next_non_newline_index()
    for key in options:
        if head(p, i, {key}) and not _boundary(p, i, operand=key in _SUPPLIES):
            args.append(_option(p, i))
            i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            yield "layer", arg
        else:
            for child in arg.arguments:
                yield ("scalar" if arg.kind in _SCALARS else "literal"), child


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
            if not name:
                v.error(_INVALID, "Expected a nonempty layer name", arg)
            else:
                v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
                if layer_type(v, scope, arg) in {"edge", "error", "invalid"}:
                    v.error("semantic.pex.polygon", "Expected a polygon layer", arg)
        elif arg.kind == "BY NET":
            for net in arg.arguments:
                if isinstance(net, ast.StringLiteral) and not net.value:
                    v.error(_INVALID, "Expected a nonempty net name", net)
        elif arg.kind in _SCALARS:
            value, = arg.arguments
            v._validate_value(value, scope, context="scalar")
            x = constant_number(value, lookup=lookup, on_error=v.error,
                                require_finite=arg.kind in {"COUNT", "MINSTEP"})
            if x is None:
                continue
            if arg.kind == "COUNT" and (x <= 0 or not x.is_integer() or not integral_operand(value, lookup)):
                v.error(_INVALID, "COUNT requires a positive integer", value)
            elif arg.kind == "MINSTEP" and (x < 0 or not x.is_integer() or not integral_operand(value, lookup)):
                v.error(_INVALID, "MINSTEP requires a nonnegative integer", value)
            elif x < 0:
                v.error(_INVALID, "DISTANCE must be nonnegative", value)


def finish(v, statements):
    providers = {words: set() for words in _SUPPLIES.values()}
    uses = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words in providers and node.arguments:
            providers[words].add(region)
        elif words == RESISTANCE:
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption) and arg.kind in _SUPPLIES:
                    uses.append((arg, region, certain))
    for arg, region, certain in uses:
        words = _SUPPLIES[arg.kind]
        level = coverage(providers[words], region)
        if level < 2:
            report = v.error if certain and not level else v.warning
            report("semantic.pex.supply_names", arg.kind + " requires " + " ".join(words), arg)
