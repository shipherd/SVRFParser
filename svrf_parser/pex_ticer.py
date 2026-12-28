"""Time-constant reduction controls and their netlist restrictions."""

from . import ast, pex_reduce_modes
from .exceptions import ParseError
from .measurement_fields import argument, head, scalar_end
from .name_syntax import SpelledName
from .numeric_expression import integral_operand
from .pex_reduce_modes import _boundary, _issue, _peek
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEAD = ("PEX", "REDUCE", "TICER")
HEADS = {HEAD}
_OPTIONS = ("PORTMERGE", "MAXDEG", "GLOBAL")
_KEYS = {*_OPTIONS, "AUTO", "NO", "YES"}
_DETAILS = pex_reduce_modes._DETAILS | {"CLOCATION", "CLAYER", "TOTEM"}
_INVALID = "semantic.directive.invalid_value"


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _KEYS) or _boundary(p, i, required=True)


def _scalar(p, i, key):
    end = scalar_end(p, i, _reserved)
    # A wrapped arithmetic operator belongs to this value, not the next row.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
    if end is None:
        _issue(p, i, key + " requires a numeric value")
    for j in range(i + 1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, key + " requires a numeric value")
    try:
        value = argument(p, _KEYS, key, "a numeric value", numeric=True)
    except ParseError as error:
        # Keep trailing options with a malformed group, not the next statement.
        end = p._next_non_newline_index(end)
        while not _boundary(p, end):
            if p.tokens[end].raw == "[":
                end = p._segmenter.closing_bracket(end) or end
            end = p._next_non_newline_index(end + 1)
        error.recovery_end = error.recovery_limit = end
        raise
    if not isinstance(value, ast.NumberLiteral):
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def _flag(p, i):
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i)


def _option(p, i, key, *, auto_only=False):
    if key == "GLOBAL":
        return _flag(p, i)
    p.pos = i + 1
    j = _peek(p)
    values = []
    if key == "MAXDEG" and head(p, j, {"AUTO"}) and not _boundary(p, j, required=True):
        values.append(_flag(p, j))
    elif auto_only:
        _issue(p, j, "Expected AUTO when MAXDEG has no preceding frequency")
    elif not head(p, j, _KEYS) and not _boundary(p, j, required=True):
        values.append(_scalar(p, j, key))
    return p._finish_node(ast.GeometryOption(key, values), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    i = _peek(p)
    if head(p, i, {"NO"}) and not _boundary(p, i, required=True):
        args = [_flag(p, i)]
        i = _peek(p)
    elif head(p, i, {"MAXDEG"}) and not _boundary(p, i):
        # Automatic degree selection is also documented as a standalone form.
        args = [_option(p, i, "MAXDEG", auto_only=True)]
        i = _peek(p)
    else:
        args = [_scalar(p, i, "PEX REDUCE TICER")]
        i = _peek(p)
        for key in _OPTIONS:
            if head(p, i, {key}) and not _boundary(p, i, required=True):
                args.append(_option(p, i, key))
                i = _peek(p)
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after PEX REDUCE TICER")
    return ast.Directive(words, args, **p._loc(start))


def _values(node):
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            yield "frequency", field
        elif field.arguments and not isinstance(field.arguments[0], ast.GeometryOption):
            yield field.kind, field.arguments[0]


def fields(node):
    for _, value in _values(node):
        yield "scalar", value


def validate(v, node, scope):
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for key, value in _values(node):
        v._validate_value(value, scope, context="scalar")
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=key == "MAXDEG")
        if x is None:
            if key != "MAXDEG" and isinstance(value, ast.NumberLiteral):
                v.error(_INVALID, "Expected a finite TICER value", value)
            continue
        if key == "frequency" and x <= 0:
            v.error(_INVALID, "Expected a positive TICER frequency", value)
        elif key == "PORTMERGE" and x < 0:
            v.error(_INVALID, "Expected a nonnegative PORTMERGE range", value)
        elif key == "MAXDEG" and (not x.is_integer() or not 2 <= x <= 12 or not integral_operand(value, lookup)):
            v.error(_INVALID, "MAXDEG requires an integer from 2 to 12", value)
    last = node.arguments[-1]
    if isinstance(last, ast.GeometryOption) and last.kind == "GLOBAL":
        if node.arguments[1].kind == "PORTMERGE":
            v.error("semantic.directive.argument_shape", "GLOBAL and PORTMERGE require different extraction flows", last)
        else:
            v.warning("semantic.pex.deprecated_ticer_global", "Deprecated TICER option GLOBAL", last)


def finish(v, statements):
    enabled, forced_off, modes = set(), set(), set()
    requests = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == HEAD:
            first = node.arguments[0]
            if not isinstance(first, ast.GeometryOption) or first.kind != "NO":
                enabled.add(region)
        elif words in pex_reduce_modes.HEADS:
            mode = node.arguments[0].kind
            if mode == "FORCE":
                forced_off.add(region)
            elif mode == "YES":
                modes.add(region)
        elif words == ("PEX", "NETLIST"):
            requests.append((node, region))
    for node, region in requests:
        level = coverage_excluding(enabled, forced_off, region)
        if not level:
            continue
        # Other enabled reduction modes already diagnose shared detail fields.
        shared = coverage(modes, region)
        for option in node.arguments:
            if not isinstance(option, ast.GeometryOption):
                continue
            key = option.kind.split()[0]
            if key not in _DETAILS or shared and key in pex_reduce_modes._DETAILS:
                continue
            report = v.error if key == "TOTEM" and level == 2 else v.warning
            report("semantic.pex.reduce_netlist", "Netlist option conflicts with TICER reduction", option)
