"""Per-layer input merging and hierarchical top-layer selection."""

from . import ast, layer_fields
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_slots import _name
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .numeric_expression import valid_layer_literal
from .semantic_original_layers import require_original
from .tokens import TokenType as T


MERGE = ("LAYOUT", "MERGE", "ON", "INPUT")
TOP = ("LAYOUT", "TOP", "LAYER")
HEADS = {MERGE, TOP}
_MODES = {"YES", "NO"}
_PREFIX = "semantic.layout_input_layers."
_POSTFIX = {"SIZE", "COPY", "NET", "WITH", "AND"}


def _postfix(p, op):
    if not (head(p, op, _POSTFIX) or head(p, op, p._segmenter.config.measurement_ops)):
        return False
    word = p.tokens[op].value
    j = p._next_non_newline_index(op+1)
    if p.tokens[j].raw in {":", "::"}:
        return False
    if word == "SIZE":
        return head(p, j, {"BY"})
    if word == "COPY":
        return not p._segmenter.can_start_expression_token(p.tokens[j]) or p._field_definition(j)
    if word == "NET" and p.tokens[j].type == T.STRING:
        end = p._next_non_newline_index(j+1)
        return layer_fields.boundary(p, end)
    if word == "WITH" and head(p, j, {"WIDTH"}):
        j = p._next_non_newline_index(j+1)
    elif word in {"WITH", "NET"}:
        return False
    return p.tokens[j].raw in p._segmenter.config.comparison_symbols


def _prefix_operation(p, op):
    # Count inputs after the entire operator. A qualified input can begin
    # with a command word without introducing another statement.
    if not p._field_starts_statement(op):
        return False
    kind, _, end = p._segmenter.expression_head(op)
    left = p._next_non_newline_index(end if kind else op+1)
    right = atom_end(p, left)
    if right is None or right == left+1 and p._field_starts_statement(left):
        return False
    if p.tokens[op].value == "AND" and p.tokens[right].raw in p._segmenter.config.comparison_symbols:
        return True
    end = atom_end(p, right)
    return (end is not None and not p._field_definition(right)
            and (end > right+1 or not (p._field_starts_statement(right)
                                      or head(p, right, p._segmenter.config.modifier_starters))))


def _field_end(p, i):
    """Return the field end, or None if the next statement owns this token."""
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES:
        if t.raw == "(" and (end := atom_end(p, i)) is not None and _postfix(p, end):
            return None
        return None if layer_fields.boundary(p, i) else i+1

    # Check the entire name before definition lookahead can cross a dangling separator.
    end = _name_end(p, i, wrap=True)
    if p.tokens[end].raw in {":", "::"}:
        layer_fields.issue(p, end, "Incomplete qualified name")
    if p._field_definition(i) or (end == i+1 and t.type == T.IDENT and p._field_starts_statement(i)
                                  and (t.value != "MASK" or match_tokens(p.tokens, i))):
        return None
    if _postfix(p, end):
        return None
    if next_field_infix(p, i):
        if p.tokens[end].value == "NOT":
            op = p._next_non_newline_index(end+1)
            if head(p, op, p._segmenter.config.measurement_ops):
                return None if _postfix(p, op) else end
        if not _prefix_operation(p, end):
            return None
    return end


def _qualified(p, i, end):
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            layer_fields.issue(p, j, "Unterminated name")
        if part.type == T.IDENT and "?" in part.raw:
            layer_fields.issue(p, j, "Quote wildcard names")
    return _name(p, i, end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    merge = tuple(words) == MERGE
    args = []
    conflict = None
    while True:
        i = p._next_non_newline_index()
        end = _field_end(p, i)
        if end is None:
            break
        t = p.tokens[i]
        mode = merge and end == i+1 and head(p, i, _MODES)
        # Recover through the mixed list, but not through a following operation.
        if args and conflict is None and (mode or isinstance(args[0], ast.GeometryOption)):
            conflict = t
        if end > i+1 and t.type != T.NUMBER:
            args.append(_qualified(p, i, end))
        elif mode:
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(t.value, []), i))
        elif merge and (t.type == T.NUMBER or t.raw in {"+", "-"}):
            j = i if t.type == T.NUMBER else p._next_non_newline_index(i+1)
            if p.tokens[j].type != T.NUMBER or j != i and _field_end(p, j) is None:
                layer_fields.issue(p, i, "Expected an original layer number")
            p.pos = j+1
            value = p.tokens[j].value
            args.append(p._finish_node(ast.NumberLiteral(-value if t.raw == "-" else value), i))
        else:
            if t.type not in {T.IDENT, T.STRING}:
                layer_fields.issue(p, i, "Expected an original layer name")
            args.append(layer_fields.operand(p, i))
    if conflict is not None:
        raise ParseError("A merge switch must appear alone", conflict.line, conflict.col, conflict,
                         recovery_end=i, recovery_limit=i)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield ("literal" if isinstance(arg, ast.GeometryOption) else "layer"), arg


def validate(v, node, scope):
    command = " ".join(node.keywords)
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an argument for " + command, node)
    for role, arg in fields(node):
        if role == "literal":
            continue
        if isinstance(arg, ast.NumberLiteral):
            if not valid_layer_literal(arg):
                v.error(_PREFIX + "layer_number", "Original layer number must be an integer from 0 to 1048575", arg)
            continue
        name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", arg)
            continue
        v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
        require_original(v, arg, scope, _PREFIX + "original_layer", command + " requires an original input layer")


def finish(v, statements):
    # Lists accumulate unless a switch is active on the same path.
    seen, switches = set(), set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != MERGE or not node.arguments:
            continue
        switch = isinstance(node.arguments[0], ast.GeometryOption)
        level = coverage(seen if switch else switches, region)
        if level:
            (v.error if level == 2 else v.warning)(
                _PREFIX + "duplicate", "LAYOUT MERGE ON INPUT cannot repeat with YES or NO", node)
        seen.add(region)
        if switch:
            switches.add(region)
