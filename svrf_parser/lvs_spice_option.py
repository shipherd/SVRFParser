"""SPICE diagnostics and instance-name options."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("LVS", "SPICE", "OPTION")}
_FLOATING = ("LVS", "SPICE", "ALLOW", "FLOATING", "PINS")
_FLAGS = ("F", "S", "X")


def _prefix_operation(p, op):
    if not p._field_starts_statement(op):
        return False
    # Count inputs after the full operator. A nested operation on the right
    # of an infix is not two inputs, and a counted AND needs only one.
    kind, _, end = p._segmenter.expression_head(op)
    left = p._next_non_newline_index(end if kind else op + 1)
    right = atom_end(p, left)
    if right is None or p._field_starts_statement(left):
        return False
    if p.tokens[op].value == "AND" and p.tokens[right].raw in p._segmenter.config.comparison_symbols:
        return True
    return (atom_end(p, right) is not None and not head(p, right, p._segmenter.config.modifier_starters)
            and not p._field_definition(right) and not p._field_starts_statement(right))


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "{":
        return True
    # An attached, dangling qualifier must not borrow the next statement's name.
    if t.type in NAME_PART_TYPES:
        sep = p.tokens[i+1]
        if (sep.raw in {":", "::"} and t.end_offset == sep.offset
                and (p.tokens[i+2].type not in NAME_PART_TYPES or sep.end_offset != p.tokens[i+2].offset)):
            return False
    if directive_scalars.boundary(p, i):
        # Even an invalid field belongs here before a complete prefix operation.
        if (t.type in {T.IDENT, T.STRING} and not p._field_starts_statement(i)
                and next_field_infix(p, i)):
            return not _prefix_operation(p, i + 1)
        return True
    if t.type not in NAME_PART_TYPES and t.raw != "(":
        return False
    op = atom_end(p, i)
    if op is None:
        return False
    if head(p, op, {"SIZE"}):
        return head(p, p._next_non_newline_index(op+1), {"BY"})
    if head(p, op, p._segmenter.config.measurement_ops) or head(p, op, {"AND"}):
        return p.tokens[p._next_non_newline_index(op+1)].raw in p._segmenter.config.comparison_symbols
    # The scalar boundary already distinguishes prefix and postfix COPY.
    return t.raw == "(" and not head(p, op, {"COPY"}) and p._segmenter.infix_after_input(op)


def _issue(p, i):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError("Expected an LVS SPICE option", t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    while not _boundary(p, i := p._next_non_newline_index()):
        t = p.tokens[i]
        if (t.type not in {T.IDENT, T.STRING} or p.tokens[i + 1].raw in {":", "::"}
                or t.type == T.STRING and not closed_string(t.raw)):
            _issue(p, i)
        p.pos = i + 1
        if t.type == T.STRING:
            field = ast.StringLiteral(t.value)
        elif t.value in _FLAGS:
            field = ast.GeometryOption(t.value, [])
        else:
            field = ast.TraceName(t.raw)
        args.append(p._finish_node(field, i))
    return ast.Directive(words, args, **p._loc(start))


def _invalid(args):
    last = -1
    for field in args:
        if not isinstance(field, ast.GeometryOption) or field.kind not in _FLAGS:
            return field
        rank = _FLAGS.index(field.kind)
        if rank <= last:
            return field
        last = rank
    return None


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an LVS SPICE option", node)
    elif (site := _invalid(node.arguments)) is not None:
        v.error("semantic.directive.invalid_value", "Invalid LVS SPICE option or option order", site)


def finish(v, statements):
    disabled, flags = set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == _FLOATING and args == ["NO"] and type(args[0]) is str:
            disabled.add(region)
        elif words in HEADS and args and _invalid(args) is None and args[0].kind == "F":
            flags.append((args[0], region))
    for flag, region in flags:
        if coverage(disabled, region):
            v.warning("semantic.lvs_spice.ignored_option", "F is ignored when floating pins are disabled", flag)
