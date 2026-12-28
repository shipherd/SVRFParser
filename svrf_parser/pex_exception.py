"""PEX diagnostic names and their per-exception severity limits."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import argument, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName, ascii_name_key
from .numeric_expression import FUNCTIONS, integral_operand
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


HEAD = ("PEX", "EXCEPTION", "SEVERITY")
HEADS = {HEAD}
LIMITS = dict.fromkeys((
    "ALIAS_DEPRECATION_MESSAGE", "BAMAPFILE_PINEXCEPT", "BAMAPFILE_SYNTAX_ERROR",
    "CHECK_ALL_UNMAPPED_CALIBRATED", "CHECK_ALL_UNMAPPED_LAYER", "CHECK_INVALID_VALUES",
    "COLOR_SHIFT_CONFLICT", "CONTACT_LAYER_CONNECTIVITY", "DATA_ON_LAYER_MAPPED_TO_NON_CALIBRATED",
    "DRC_PEX_UNMAP_NON_EMPTY_LAYER", "EMPTY_AFTER_CLEANING", "IGNORE_EXPLICIT_UNMAPPED_LAYER",
    "IGNORE_UNDEFINED_LAYER", "IGNORE_UNMAPPED_LAYER", "LVS_REQUIRED_MODEL_LAYER",
    "MAP_NOT_CALIBRATED_LAYER", "MAP_UNDEFINED_LAYER", "NO_GROUND_NETNAME", "PEX_DEF_MAP_CHECK",
    "PEX_DETECT_SHORTS", "PROBE_OUTSIDE_NET", "RGATE_DELTA_NOT_ALLOWED", "UNMAP_UNDEFINED_LAYER",
    "VIA_MAPPED_TO_CONDUCTOR", "XCELL_NOT_FOUND", "ZERO_THICKNESS_LAYER",
), 2)
LIMITS.update(MULTIPLEIDX_PORTS_WARNING=1, MULTI_LAYER_PIN_NETLIST_CONNECTION=1)


def _dangling(p, i):
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                return j
            j += 2
    return None


def _reserved(p, i):
    if p.tokens[i].raw == "$":
        return p.tokens[i+1].type not in NAME_PART_TYPES or directive_scalars.boundary(p, i+1, field=True)
    return directive_scalars.reserved(p, i)


def _wrapped_level(p, i, end):
    # Keep source positions but remove line breaks inside signs and function calls.
    tokens = [t for t in p.tokens[i:end] if t.type != T.NEWLINE]
    view = type(p)(tokens + [p.tokens[-1]], p.filename, p.source_text, p.strict)
    value = view._parse_expression(35, context="scalar")
    if view.pos != len(tokens):
        directive_scalars.issue(p, i, "Expected a numeric PEX severity")
    p.pos = end
    return value


def _level(p):
    i = p._next_non_newline_index()
    dangling = _dangling(p, i)
    if dangling is not None:
        directive_scalars.issue(p, dangling, "Expected a qualified name")
    end = scalar_end(p, i, _reserved)
    # The expression parser also takes infix operators from the next row.
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if (p.tokens[op].raw == "(" and p.tokens[end-1].type == T.IDENT
                and p.tokens[end-1].value in FUNCTIONS and p.tokens[end-2].raw not in {":", "::", "$"}):
            end = scalar_end(p, op, _reserved)
        elif p.tokens[op].raw in {"+", "-", "*", "/", "%", "^"}:
            end = scalar_end(p, p._next_non_newline_index(op + 1), _reserved)
        else:
            break
    if end is None:
        directive_scalars.issue(p, i, "Expected a numeric PEX severity")
    quoted = wrapped = False
    previous = p.tokens[i]
    for j in range(i + 1, end):
        t = p.tokens[j]
        if t.type == T.NEWLINE:
            if previous.raw in {":", "::"}:
                directive_scalars.issue(p, j-1, "Expected a qualified name")
            wrapped = True
            continue
        quoted |= t.type == T.STRING
        # Grouped geometry modifiers and brackets can disappear in the shared AST.
        if (t.raw == "[" or t.type in {T.IDENT, T.STRING} and previous.raw not in {":", "::"}
                and (previous.type in NAME_PART_TYPES or previous.raw == ")" or _reserved(p, j))):
            directive_scalars.issue(p, i, "Expected a numeric PEX severity")
        previous = t
    try:
        value = (_wrapped_level(p, i, end) if wrapped else
                 argument(p, (), "PEX EXCEPTION SEVERITY", "a numeric severity", numeric=True))
    except ParseError as error:
        # Bound both expression parsers to the field in the original token stream.
        error.recovery_end = error.recovery_limit = end
        raise
    if quoted:
        for ref in value.walk():
            if isinstance(ref, ast.LayerRef) and ref.source_text:
                ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    if directive_scalars.boundary(p, end-1):
        directive_scalars.issue(p, end-1, "Expected SEVERITY in PEX EXCEPTION")
    p.pos = end
    i = p._next_non_newline_index()
    dangling = _dangling(p, i)
    if dangling is not None:
        directive_scalars.issue(p, dangling, "Expected a PEX exception name")
    if p.tokens[i].type != T.IDENT or directive_scalars.boundary(p, i):
        directive_scalars.issue(p, i, "Expected a PEX exception name")
    p.pos = i + 1
    name = p._finish_node(ast.TraceName(p.tokens[i].raw), i)
    value = _level(p)
    i = p._next_non_newline_index()
    if _dangling(p, i) is not None or not directive_scalars.boundary(p, i):
        directive_scalars.issue(p, i, "Unexpected field after PEX EXCEPTION SEVERITY")
    return ast.Directive(words, [name, value], **p._loc(start))


def _typed(node):
    # The legacy PEX fallback can retain an incomplete head during recovery.
    return len(node.arguments) == 2 and isinstance(node.arguments[0], ast.TraceName)


def fields(node):
    if not _typed(node):
        return
    name, value = node.arguments
    yield "literal", name
    yield "scalar", value


def validate(v, node, scope):
    if not _typed(node):
        v.error("semantic.directive.argument_shape", "Expected a PEX exception name and severity", node)
        return
    name, value = node.arguments
    limit = LIMITS.get(ascii_name_key(name.name))
    if limit is None:
        v.error("semantic.pex.unknown_exception", "Unknown PEX exception name", name)
    v._validate_value(value, scope, context="scalar")
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    level = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
    if level is None or limit is None:
        return
    if not level.is_integer() or not 0 <= level <= limit or not integral_operand(value, lookup):
        v.error("semantic.directive.invalid_value", "Invalid severity for this PEX exception", value)
    else:
        # Retain the setting visible here for deck-wide diagnostic checks.
        v.output_numbers[id(value)] = int(level)


def setting(v, node, name):
    if not _typed(node):
        return None
    key, value = node.arguments
    if ascii_name_key(key.name) == name:
        return v.output_numbers.get(id(value))
    return None


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != HEAD or not _typed(node):
            continue
        name = node.arguments[0]
        key = ascii_name_key(name.name)
        if key not in LIMITS:
            continue
        owners = seen.setdefault(key, set())
        level = coverage(owners, region)
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.pex.duplicate_exception", "Repeated PEX exception setting", name)
        owners.add(region)
