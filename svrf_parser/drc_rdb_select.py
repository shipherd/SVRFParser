"""DRC results selection by operation and rule or group name."""

from . import ast, directive_scalars, rule_groups
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .lvs_insert_text import _postfix
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span
from .tokens import TokenType as T


HEADS = {("DRC", "SELECT", "RDB"), ("DRC", "UNSELECT", "RDB")}
_OPERATIONS = {"DEN", "NAR", "DFMRDB"}


def reject_prefix(p):
    # A report label before a separate command is not part of a qualified layer name.
    i = p.pos
    if p.tokens[i].type != T.IDENT or p.tokens[i+1].raw != ":":
        return
    colon = p.tokens[i+1]
    if p.tokens[i].end_offset != colon.offset or colon.end_offset == p.tokens[i+2].offset:
        return
    hit = match_tokens(p.tokens, i+2)
    if hit and tuple(hit[0].name.split()) in HEADS:
        raise ParseError("Unexpected label before RDB selection", colon.line, colon.col, colon,
                         recovery_end=i+2, recovery_limit=i+2)


def _separator(token):
    return token.type == T.SYMBOL and token.raw in {":", "::"}


def _operand_boundary(p, i):
    if directive_scalars.boundary(p, i):
        return True
    op = atom_end(p, i)
    return op is not None and _postfix(p, op)


def _name_end(p, i):
    # A qualifier can connect two compact patterns across spaces or comments.
    end = rule_groups.field_end(p.tokens, i, p.length)
    while True:
        attached = _separator(p.tokens[end-1])
        sep = end-1 if attached else p._next_non_newline_index(end)
        if not _separator(p.tokens[sep]):
            return end
        j = p._next_non_newline_index(sep+1)
        t = p.tokens[j]
        if t.type not in NAME_PART_TYPES and not (t.type == T.SYMBOL and t.raw in {"?", "*"}):
            return sep+1
        if p.tokens[sep].end_offset != t.offset:
            # Keep spaced definitions intact, but never repair a dangling
            # separator with the first token of a separate statement.
            if attached or j != sep+1:
                if _operand_boundary(p, j):
                    return sep+1
            elif (p._segmenter.can_start_expression_token(p.tokens[j+1])
                  and p._field_starts_statement(j) and not _operand_boundary(p, j+1)):
                return sep+1
        end = rule_groups.field_end(p.tokens, j, p.length)


def _field_end(p, i):
    t = p.tokens[i]
    if not rule_groups.part(t):
        if t.type == T.SYMBOL and t.raw == "(" and p._field_definition(p._next_non_newline_index(i+1)):
            return i
        return None if t.raw == "{" or _operand_boundary(p, i) else i

    end = _name_end(p, i)
    if _separator(p.tokens[end-1]):
        return end
    if p._field_definition(i):
        return None
    if t.type not in NAME_PART_TYPES or atom_end(p, i) != end:
        return end
    if end == i+1 and t.type == T.IDENT and p._field_starts_statement(i):
        return None
    if p.tokens[end].type != T.IDENT or rule_groups.field_end(p.tokens, end, p.length) != end+1:
        return end
    # Count inputs after the whole operator, not the first word of its head.
    if next_field_infix(p, i):
        if p.tokens[end].value == "NOT":
            op = p._next_non_newline_index(end+1)
            if head(p, op, p._segmenter.config.measurement_ops):
                return None if _postfix(p, op) else end
        return end if _prefix_operation(p, end) else None
    if _postfix(p, end) or head(p, end, {"COPY", "NET", "WITH"}) and directive_scalars.boundary(p, i):
        return None
    return end


def _issue(p, i, message):
    end = i
    while (tail := _field_end(p, end)) is not None:
        if p.tokens[end].raw == "[":
            tail = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            tail = atom_end(p, end) or end+1
        end = p._next_non_newline_index(max(end + 1, tail))
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        end = _field_end(p, i)
        if end is None:
            break
        t = p.tokens[i]
        if end == i + 1 and t.type == T.IDENT and t.value in _OPERATIONS:
            field = ast.GeometryOption(t.value, [])
        else:
            if not args:
                _issue(p, i, "Expected DEN, NAR or DFMRDB")
            if end == i or t.raw == "." and all(x.raw == "." for x in p.tokens[i:end]):
                _issue(p, i, "Expected a rule or group name")
            for j in range(i, end):
                if _separator(p.tokens[j]) and (j == i or j == end-1 or _separator(p.tokens[j-1])):
                    _issue(p, j, "Incomplete qualified check name")
                if p.tokens[j].type == T.STRING and not rule_groups.closed_string(p.tokens[j].raw):
                    _issue(p, j, "Unterminated quoted selection name")
            field = ast.StringLiteral(name_from_span(p.tokens, i, end, preserve_case=True))
        p.pos = end
        args.append(p._finish_node(field, i))
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    names = False
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            if names:
                v.error("semantic.rule_selection.option_order", "RDB operations must precede the names", arg)
        else:
            names = True
            if not arg.value:
                v.error("semantic.rule_selection.empty_name", "Expected a nonempty rule or group name", arg)
    if not names:
        v.error("semantic.directive.missing_argument", "Expected an RDB operation and a rule or group name", node)
