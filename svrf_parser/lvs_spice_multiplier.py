"""Literal parameter names for SPICE multiplier recognition."""

from . import ast, rectangles
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES
from .pex_slots import _prefix_operation
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("LVS", "SPICE", "MULTIPLIER", "NAME")}


def _statement_head(p, i):
    return (p.tokens[i].type == T.IDENT
            and p.tokens[p._next_non_newline_index(i+1)].raw not in {":", "::"}
            and p._field_starts_statement(i))


def _infix(p, op, *, can_be_name=True):
    seg = p._segmenter
    if op is None or not head(p, op, seg.config.infix_words | {"WITH", "NET"}):
        return False
    kind, words, end = seg.expression_head(op)
    if kind == "primary" or not kind and p.tokens[op].value == "WITH":
        return False
    # Count operands after the entire operator, not after its first word.
    left = p._next_non_newline_index(end if words else op+1)
    comparison = p.tokens[left].raw in seg.config.comparison_symbols
    if kind == "width" or words == ("NOT", "ANGLE"):
        return comparison
    if p.tokens[op].value == "AND" and comparison:
        return True
    if not seg.can_start_expression_token(p.tokens[left]) or p._field_definition(left):
        return False
    if not can_be_name or not p._field_starts_statement(op) or _statement_head(p, left):
        return True
    right = atom_end(p, left)
    if right is None:
        return True
    if p.tokens[right].type == T.NEWLINE:
        right = p._next_non_newline_index(right)
        if p.tokens[right].col <= p.tokens[op].col or seg.starts_infix_line(right):
            return True
    # A polygon-count AND needs just one input layer.
    if p.tokens[op].value == "AND" and p.tokens[right].raw in seg.config.comparison_symbols:
        return False
    return (not seg.can_start_expression_token(p.tokens[right]) or p._field_definition(right)
            or _statement_head(p, right) or head(p, right, {"SINGULAR", "ENDPOINT", "CONNECTED", "LVSCAREFUL"}))


def _left_operand(p, op, *, can_be_name=True):
    if (op is None or p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"}
            or p._field_definition(op)):
        return False
    seg = p._segmenter
    word = p.tokens[op].value
    kind, words, end = seg.expression_head(op)
    if not kind:
        end = op+1
    arg = p._next_non_newline_index(end)
    if word == "SIZE":
        return head(p, arg, {"BY"})
    if word == "COPY":
        return (not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
                or arg != end and _statement_head(p, arg))
    if word == "RECTANGLE" or words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    if kind == "selection":
        # Bounds and HOLES flags can precede a prefix selection's own layer.
        stop = end
        while True:
            if p.tokens[arg].raw in seg.config.comparison_symbols:
                stop = scalar_end(p, p._next_non_newline_index(arg+1), _statement_head)
                if stop is None:
                    return True
            elif word == "HOLES" and head(p, arg, {"EMPTY", "INNER", "SINGULAR", "ALSO", "PRECISE"}):
                stop = arg+1
            else:
                break
            arg = p._next_non_newline_index(stop)
        if stop == end and words[-1] not in {"HOLES", "DONUT"}:
            return False
        return (atom_end(p, arg) is None or p._field_definition(arg) or _statement_head(p, arg)
                or arg != stop and seg.starts_infix_line(arg))
    if word == "ANGLE":
        return p.tokens[arg].raw in seg.config.comparison_symbols
    if word == "INTERACT":
        right = atom_end(p, arg)
        if right is not None and head(p, right, {"EVEN", "ODD"}):
            return True
    if not kind and word == "NOT" and head(p, arg, seg.config.prefix_boolean_ops):
        op = arg
    return _infix(p, op, can_be_name=can_be_name)


def _name_end(p, i):
    end = i + 1
    while p.tokens[sep := p._next_non_newline_index(end)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            break
        # An attached, dangling separator must not claim the next statement.
        if (p.tokens[end-1].end_offset == p.tokens[sep].offset
                and p.tokens[sep].end_offset != p.tokens[part].offset
                and (p._field_definition(part) or _statement_head(p, part) or next_field_infix(p, part))):
            break
        end = part + 1
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        op = atom_end(p, i)
        if op is None or not head(p, op, p._segmenter.config.infix_words | {"NOT"}):
            return False
        rhs = p._next_non_newline_index(op+1)
        return p._segmenter.can_start_expression_token(p.tokens[rhs]) and not p._field_definition(rhs)
    if t.type not in NAME_PART_TYPES:
        return False
    end = _name_end(p, i)
    if p.tokens[p._next_non_newline_index(end)].raw in {":", "::"}:
        return False
    if p._field_definition(i) or _statement_head(p, i):
        return True
    if not next_field_infix(p, i):
        return False
    # Keep the final name before a prefix operation but not an infix left operand.
    return _statement_head(p, p._next_non_newline_index(end+1)) or not _prefix_operation(p, end)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end + 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _multiplier_end(p, i):
    """Return the field's end, or None when the next statement owns it."""
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return None if _left_operand(p, end, can_be_name=False) else end or i+1
    if t.type not in NAME_PART_TYPES:
        if _boundary(p, i):
            return None
        if t.raw == "[":
            return (p._segmenter.closing_bracket(i) or i) + 1
        return i+1

    end = i+1
    while p.tokens[sep := p._next_non_newline_index(end)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            return end
        # Preserve a wrapped suffix before a prefix operation, but leave a
        # dangling separator in this field when a new statement follows.
        if (p.tokens[end-1].end_offset == p.tokens[sep].offset
                and p.tokens[sep].end_offset != p.tokens[part].offset
                and (p._field_definition(part) or _statement_head(p, part) or _left_operand(p, atom_end(p, part)))):
            return end
        end = part+1
    if p._field_definition(i) or _statement_head(p, i) or _left_operand(p, end, can_be_name=t.type != T.NUMBER):
        return None
    return end


def _multiplier_issue(p, i, message):
    end = i
    while (stop := _multiplier_end(p, end)) is not None:
        end = p._next_non_newline_index(stop)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    while (end := _multiplier_end(p, i)) is not None:
        t = p.tokens[i]
        if t.type not in {T.IDENT, T.STRING}:
            _multiplier_issue(p, i, "Expected a SPICE multiplier name")
        sep = p._next_non_newline_index(end)
        if p.tokens[sep].raw in {":", "::"}:
            _multiplier_issue(p, sep, "Incomplete qualified SPICE multiplier name")
        for j in range(i, end):
            part = p.tokens[j]
            if part.type == T.STRING and not closed_string(part.raw):
                _multiplier_issue(p, j, "Unterminated SPICE multiplier name")
            if part.type == T.IDENT and "?" in part.raw:
                _multiplier_issue(p, j, "Quote wildcard names")
        p.pos = end
        if t.type == T.STRING and end == i+1:
            arg = ast.StringLiteral(t.value)
        else:
            arg = ast.TraceName("".join(k.raw for k in p.tokens[i:end] if k.type != T.NEWLINE))
        args.append(p._finish_node(arg, i))
        i = sep
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    # Names accumulate. Uniqueness applies to factors on a netlist element, not here.
    if not node.arguments:
        v.error("semantic.directive.missing_argument",
                "LVS SPICE MULTIPLIER NAME requires at least 1 argument(s)", node)
    for arg in node.arguments:
        if isinstance(arg, ast.StringLiteral) and not arg.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty SPICE multiplier name", arg)
