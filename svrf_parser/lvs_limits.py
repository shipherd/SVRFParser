"""LVS property resolution and signature limits."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, SpelledName
from .numeric_expression import integral_operand
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


PROPERTY = ("LVS", "PROPERTY", "RESOLUTION", "MAXIMUM")
SIGNATURE = ("LVS", "SIGNATURE", "MAXIMUM")
HEADS = {PROPERTY, SIGNATURE}
_ALL = {"ALL"}


def _boundary(p, i, *, field=False):
    t = p.tokens[i]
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
    # A count before prefix AND A B is not the left input of an infix operation.
    if field and p._field_starts_statement(op):
        right = atom_end(p, p._next_non_newline_index(op+1))
        if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _name_end(p, i):
    end = i + 1
    if p.tokens[i].type in NAME_PART_TYPES:
        while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
            end += 2
    return end


def _issue(p, i, message):
    end = i
    while True:
        # Do not attach a dangling qualifier to a definition on the next row.
        tail = _name_end(p, end)
        if p.tokens[end].type in NAME_PART_TYPES and p.tokens[tail].raw in {":", "::"}:
            tail += 1
        elif _boundary(p, end):
            break
        elif p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        end = p._next_non_newline_index(tail)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Expected a qualified name")
    return i


def _reserved(p, i):
    if p.tokens[i].raw == "$":
        return _boundary(p, i+1)
    return p.tokens[i].type == T.STRING or head(p, i, _ALL) or _boundary(p, i, field=True)


def _limit(p, i, command):
    if head(p, i, _ALL):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption("ALL", []), i)
    # A function-like namespace (e.g. Count::N) is not itself a call.
    name = _name_end(p, i)
    if (name > i+1 and p.tokens[name].raw == "("
            and p.tokens[name-1].end_offset != p.tokens[name].offset):
        end = name
    else:
        end = scalar_end(p, i, _reserved)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "%", "^"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _reserved)
    if end is None:
        _issue(p, i, command + " requires a numeric limit or ALL")
    for j in range(i+1, end):
        if (p.tokens[j].type in {T.IDENT, T.STRING} and p.tokens[j-1].raw not in {":", "::"}
                and _reserved(p, j)):
            _issue(p, i, command + " requires a numeric limit or ALL")
    try:
        value = argument(p, _ALL, command, "a numeric limit or ALL", numeric=True)
    except ParseError as error:
        # A balanced group can still contain a malformed expression.
        error.recovery_end = error.recovery_limit = end
        raise
    if isinstance(value, ast.NumberLiteral):
        return value
    for ref in value.walk():
        if isinstance(ref, ast.LayerRef) and ref.source_text and ref.source_text != ref.name:
            ref.name = SpelledName(ref.name, ref.source_text)
    return value


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = _peek(p)
    if not _boundary(p, i, field=True):
        command = " ".join(words)
        args.append(_limit(p, i, command))
        i = _peek(p)
        if not _boundary(p, i):
            _issue(p, i, "Unexpected field after " + command)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        if not isinstance(field, ast.GeometryOption):
            yield "scalar", field


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a numeric limit or ALL", node)
        return
    for role, field in fields(node):
        v._validate_value(field, scope, context=role)
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(field, lookup=lookup, on_error=v.error)
        positive = tuple(node.keywords) == SIGNATURE
        if x is not None and (not x.is_integer() or x < (1 if positive else 0)
                              or not integral_operand(field, lookup)):
            message = "Expected a positive integer" if positive else "Expected a nonnegative integer"
            v.error("semantic.directive.invalid_value", message, field)


def finish(v, statements):
    seen = set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != PROPERTY:
            continue
        level = coverage(seen, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.lvs_limits.duplicate_property_resolution",
                   "Repeated LVS PROPERTY RESOLUTION MAXIMUM", node)
        seen.add(region)
