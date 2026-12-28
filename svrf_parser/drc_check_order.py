"""DRC scheduling controls take rule and group selectors, not layer operands."""

from . import ast, directive_scalars, layer_fields, rule_groups, rule_selection
from .exceptions import ParseError
from .lvs_insert_text import _postfix
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span
from .pex_net_selectors import _name_end
from .tokens import TokenType as T


PRIORITIZE = ("DRC", "PRIORITIZE", "CHECK")
TERMINATE = ("DRC", "TERMINATE", "EXECUTIVE", "CHECK")
HEADS = {PRIORITIZE, TERMINATE}


def _selector_end(p, i):
    # RECON also uses this scanner for layer lists.
    t = p.tokens[i]
    if not rule_groups.part(t):
        return None if t.raw == "{" or layer_fields.boundary(p, i) else i
    # A qualified name may itself be the prefix of a compact pattern.
    base = _name_end(p, i) if t.type in NAME_PART_TYPES else i+1
    end = rule_groups.field_end(p.tokens, base-1, p.length)
    if p.tokens[end-1].raw in {":", "::"}:
        return end  # A dangling separator must not attach to a following definition.
    boundary = layer_fields.boundary(p, i) if end == base else p._field_definition(i)
    return None if boundary else end


def _order_end(p, i):
    t = p.tokens[i]
    if not rule_groups.part(t):
        if t.raw == "(":
            op = atom_end(p, i)
            if op is not None and _postfix(p, op):
                return None
        return None if t.raw == "{" or directive_scalars.boundary(p, i) else i

    # Each side of a spaced or wrapped qualifier can be a compact pattern.
    end = rule_groups.field_end(p.tokens, i, p.length)
    while True:
        attached = p.tokens[end-1].raw in {":", "::"}
        sep = end-1 if attached else p._next_non_newline_index(end)
        if p.tokens[sep].type != T.SYMBOL or p.tokens[sep].raw not in {":", "::"}:
            break
        j = p._next_non_newline_index(sep+1)
        part = p.tokens[j]
        if part.type not in NAME_PART_TYPES and not (part.type == T.SYMBOL and part.raw in {"?", "*"}):
            return sep+1
        tail = rule_groups.field_end(p.tokens, j, p.length)
        if p.tokens[sep].end_offset != part.offset:
            # Don't complete a dangling qualifier with a separate statement.
            if p._field_definition(j):
                return None if not attached and j == sep+1 and p._field_definition(i) else sep+1
            detached = attached or j != sep+1
            if tail == j+1 and (detached or p._segmenter.can_start_expression_token(p.tokens[tail])):
                if p._field_starts_statement(j) or detached and next_field_infix(p, j):
                    return sep+1
        end = tail

    if p._field_definition(i):
        return None
    if t.type not in NAME_PART_TYPES or atom_end(p, i) != end:
        return end
    if end == i+1 and t.type == T.IDENT and p._field_starts_statement(i):
        return None if layer_fields.boundary(p, i) else end
    if p.tokens[end].type != T.IDENT:
        return end
    # An operator starting a compact pattern is not an infix word.
    if p.tokens[end+1].type == T.SYMBOL and rule_groups.field_end(p.tokens, end, p.length) > end+1:
        return end
    if next_field_infix(p, i):
        if p.tokens[end].value == "NOT":
            op = p._next_non_newline_index(end+1)
            if head(p, op, p._segmenter.config.measurement_ops):
                return None if _postfix(p, op) else end
        return end if _prefix_operation(p, end) else None
    return None if _postfix(p, end) or directive_scalars.boundary(p, i) else end


def _issue(p, i, message, scan=_selector_end):
    end = i
    while (tail := scan(p, end)) is not None:
        if p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            tail = atom_end(p, end) or end+1
        end = p._next_non_newline_index(max(end+1, tail))
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    terminate = tuple(words) == TERMINATE
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        end = _order_end(p, i)
        if end is None:
            break
        t = p.tokens[i]
        if end == i or t.raw == "." and all(token.raw == "." for token in p.tokens[i:end]):
            _issue(p, i, "Expected a rule or group name", _order_end)
        if p.tokens[end-1].raw in {":", "::"}:
            _issue(p, end-1, "Incomplete qualified check name", _order_end)
        if terminate and end == i+1 and t.type == T.IDENT and t.value == "EMPTY":
            field = ast.GeometryOption("EMPTY", [])
        else:
            for j in range(i, end):
                if p.tokens[j].type == T.STRING and not rule_groups.closed_string(p.tokens[j].raw):
                    _issue(p, j, "Unterminated quoted selection name", _order_end)
            field = ast.StringLiteral(name_from_span(p.tokens, i, end, preserve_case=True))
        p.pos = end
        args.append(p._finish_node(field, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    # Repeated settings are additive; a target outside the selection has no effect.
    rule_selection.validate(v, node, scope)
