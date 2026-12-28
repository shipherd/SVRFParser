"""Global report settings for NET AREA RATIO."""

from . import ast
from .exceptions import ParseError
from .lvs_spice_multiplier import _infix, _statement_head
from .measurement_fields import atom_end, head
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("DRC", "NAR", "RDB")}
_SETTINGS = {"DETAILED": "DETAILED", "FILE": "FILE PREFIX", "ALL": "ALL LAYERS"}
_SWITCH = {"YES", "NO"}


def _keyword(p, i, choices):
    return head(p, i, choices) and p.tokens[p._next_non_newline_index(i+1)].raw not in {":", "::"}


def _bare_path(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw == "/"
            and p.tokens[i].end_offset == p.tokens[i+1].offset)


def _left_operand(p, op, *, can_be_name=True):
    if op is None or p.tokens[op].type != T.IDENT or _bare_path(p, op):
        return False
    seg = p._segmenter
    word = p.tokens[op].value
    if head(p, op, {"COPY", "SIZE"}):
        arg = p._next_non_newline_index(op+1)
        if word == "SIZE":
            return head(p, arg, {"BY"})
        return not seg.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
    kind, _, end = seg.expression_head(op)
    if kind == "selection" or word in seg.config.measurement_ops:
        # A following comparison uses the preceding layer; a prefix selection
        # supplies its own layer before the comparison.
        arg = p._next_non_newline_index(end if kind else op+1)
        return p.tokens[arg].raw in seg.config.comparison_symbols
    return _infix(p, op, can_be_name=can_be_name)


def _field_end(p, i, *, prefix=False):
    """Return the field's end, or None if it starts the next statement."""
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return None
    if t.raw == "(":
        end = atom_end(p, i)
        return None if _left_operand(p, end, can_be_name=False) else end or i+1
    if t.raw == "[":
        return (p._segmenter.closing_bracket(i) or i) + 1
    if t.type not in NAME_PART_TYPES:
        # Do not restart at a command word inside a rejected unquoted path.
        return p._compact_field_end(i, path=True) if t.raw in {"/", "$", ".", "~", "-"} else i+1
    if _bare_path(p, i):
        return i+1  # Diagnose the slash even if the directory spells an operator.

    # At a setting boundary the next definition owns its whole qualified name.
    # Inside FILE PREFIX, first check for a dangling separator.
    definition = p._field_definition(i)
    if definition and not prefix:
        return None
    end = i+1
    while p.tokens[sep := p._next_non_newline_index(end)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            return end
        # A wrapped suffix can precede a complete prefix operation.
        if ((part != sep+1 or p.tokens[end-1].end_offset == p.tokens[sep].offset)
                and p.tokens[sep].end_offset != p.tokens[part].offset
                and (p._field_definition(part) or _statement_head(p, part)
                     or prefix and _left_operand(p, atom_end(p, part)))):
            return end
        end = part+1
    if definition or _statement_head(p, i) or _left_operand(p, end, can_be_name=t.type != T.NUMBER):
        return None
    return end


def _issue(p, i, message):
    end = i
    while (stop := _field_end(p, end)) is not None:
        end = p._next_non_newline_index(stop)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _prefix(p, i):
    t = p.tokens[i]
    end = _field_end(p, i, prefix=True)
    if t.type not in {T.IDENT, T.STRING} or end is None or _keyword(p, i, _SETTINGS):
        _issue(p, i, "Expected a name after FILE PREFIX")
    sep = p._next_non_newline_index(end)
    if p.tokens[sep].raw in {":", "::"}:
        _issue(p, sep, "Incomplete qualified prefix name")
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _issue(p, j, "Unterminated prefix name")
        if part.type == T.IDENT and "?" in part.raw:
            _issue(p, j, "Quote wildcard names")
    p.pos = end
    if t.type == T.STRING and end == i+1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    name = "".join(part.raw for part in p.tokens[i:end] if part.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(name), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    # Omitted settings leave local report options intact, unlike explicit NO.
    while _field_end(p, i := p._next_non_newline_index()) is not None:
        if not _keyword(p, i, _SETTINGS):
            _issue(p, i, "Unexpected field in DRC NAR RDB")
        key = _SETTINGS[p.tokens[i].value]
        j = p._next_non_newline_index(i+1)
        if key != "DETAILED":
            tail = key.split()[1]
            if not _keyword(p, j, {tail}) or _field_end(p, j) is None:
                _issue(p, j, "Expected " + tail + " in " + key)
            j = p._next_non_newline_index(j+1)
        if key == "FILE PREFIX":
            value = _prefix(p, j)
        else:
            if not _keyword(p, j, _SWITCH) or _field_end(p, j) is None:
                _issue(p, j, "Expected YES or NO after " + key)
            p.pos = j+1
            value = p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j)
        args.append(p._finish_node(ast.GeometryOption(key, [value]), i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        yield "literal", option.arguments[0]


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a DRC NAR RDB setting", node)
    for _, value in fields(node):
        if isinstance(value, ast.StringLiteral) and not value.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty prefix name", value)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        for option in node.arguments:
            owners = seen.setdefault(option.kind, set())
            level = coverage(owners, region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.drc_nar_rdb.duplicate", "Repeated DRC NAR RDB setting", option)
            owners.add(region)
