"""Case-sensitive layout audit properties and ordered string values."""

import os
import re

from . import ast, directive_scalars
from .exceptions import ParseError
from .lexer import Lexer
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, name_from_span
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("LAYOUT", "PROPERTY", "AUDIT")}
_MODES = {"APPEND", "REPLACE"}
_ENV = re.compile(r"\$(?:([A-Za-z_][A-Za-z_0-9]*)|\{([A-Za-z_][A-Za-z_0-9]*)\})")
_INVALID = "semantic.directive.invalid_value"


def _field_end(p, i):
    # A compact path can end at a qualifier before a quoted or wrapped part.
    while True:
        end = i+1 if p.tokens[i].type == T.STRING else p._compact_field_end(i)
        sep = end-1 if p.tokens[end-1].raw in {":", "::"} else p._next_non_newline_index(end)
        if p.tokens[sep].raw not in {":", "::"}:
            return end
        part = p._next_non_newline_index(sep+1)
        if p.tokens[part].type not in NAME_PART_TYPES:
            return sep+1
        # A dangling separator must not borrow a following definition or operation.
        if (sep <= end and p.tokens[sep].end_offset != p.tokens[part].offset
                and (p.tokens[sep-1].end_offset == p.tokens[sep].offset or part != sep+1)
                and _starts_statement(p, part, atom_end(p, part))):
            return sep+1
        i = part


def _starts_statement(p, i, end):
    if end is None:
        return False
    if p._field_definition(i) or end == i+1 and p.tokens[i].type == T.IDENT and p._field_starts_statement(i):
        return True
    if p.tokens[end].type == T.IDENT and (
            p._compact_field_end(end) != end+1 or p.tokens[p._next_non_newline_index(end+1)].raw in {":", "::"}):
        return False
    # A negated measurement may supply its own input or follow one directly.
    op = p._next_non_newline_index(end+1) if head(p, end, {"NOT"}) else end
    if head(p, op, p._segmenter.config.measurement_ops):
        return p.tokens[p._next_non_newline_index(op+1)].raw in p._segmenter.config.comparison_symbols
    if next_field_infix(p, i):
        return not _prefix_operation(p, end)
    if head(p, end, {"SIZE"}) and head(p, p._next_non_newline_index(end+1), {"BY"}):
        return True
    if (head(p, end, {"AND"})
            and p.tokens[p._next_non_newline_index(end+1)].raw in p._segmenter.config.comparison_symbols):
        return True
    # Generic statement lookahead only sees qualifiers on the same line.
    if end > i+1 and p.tokens[i].type == T.IDENT and p.tokens[i+1].type == T.NEWLINE:
        return False
    return directive_scalars.boundary(p, i)


def _boundary(p, i):
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _field_end(p, i)
        if p.tokens[end-1].raw in {":", "::"} or end > i+1 and atom_end(p, i) != end:
            return False
        return _starts_statement(p, i, end)
    if p.tokens[i].raw == "(":
        return _starts_statement(p, i, atom_end(p, i))
    return directive_scalars.boundary(p, i)


def _error(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is None:
                p.pos = end
                reject_bracket_field(p, "A layout audit string")
            end = close + 1
        elif p.tokens[end].type in NAME_PART_TYPES or p.tokens[end].raw == "$":
            end = _field_end(p, end)
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end+1
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end):
    start = p._cur()
    # AUDIT may be the name of the next assignment or rule check.
    if p._field_definition(end-1):
        p.pos = end-1
        return ast.Directive(words[:-1], [], **p._loc(start))
    p.pos = end
    args = []
    mode = None
    while not _boundary(p, i := p._next_non_newline_index()):
        t = p.tokens[i]
        end = _field_end(p, i)
        if end == i+1 and head(p, i, _MODES):
            mode = t.value
            break
        path = end > i+1 and t.raw in {"/", "\\", ".", "~"}
        if t.type not in {T.IDENT, T.STRING} and t.raw != "$" and not path:
            _error(p, i, "Expected a layout audit string")
        for j in range(i, end):
            token = p.tokens[j]
            if token.type == T.STRING and not closed_string(token.raw):
                _error(p, j, "Unterminated audit string")
            if token.raw in {"+", "*"}:
                _error(p, j, "Quote operators in a layout audit string")
            if token.raw in {":", "::"} and (j+1 == end or p.tokens[j+1].raw in {":", "::"}):
                _error(p, j, "Incomplete audit string")
        p.pos = end
        if t.type == T.STRING and end == i+1:
            field = ast.StringLiteral(t.value)
        else:
            field = ast.TraceName("".join(k.raw for k in p.tokens[i:end] if k.type != T.NEWLINE))
        args.append(p._finish_node(field, i))
    if len(args) < 2:
        _error(p, i, "Expected an audit property value" if args else "Expected an audit property name")
    if mode:
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption(mode, []), i))
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _error(p, i, "Unexpected field after LAYOUT PROPERTY AUDIT mode")
    return ast.Directive(words, args, **p._loc(start))


def _resolved(field):
    text = field.name if isinstance(field, ast.TraceName) else field.value
    # Only component quotes remain in TraceName. A literal is already decoded.
    if isinstance(field, ast.TraceName) and ('"' in text or "'" in text):
        tokens = Lexer(text, _svrf_only=True).tokens()
        text = name_from_span(tokens, 0, len(tokens)-1, preserve_case=True)
    if not text.startswith("$"):
        return text
    match = _ENV.match(text)
    if not match:
        return None
    value = os.environ.get(match[1] or match[2])
    return value + text[match.end():] if value else None


def validate(v, node, scope):
    for field in node.arguments:
        if isinstance(field, ast.GeometryOption):
            continue
        value = _resolved(field)
        if value is None:
            v.error(_INVALID, "Unresolved audit environment variable", field)
        elif not value:
            v.error(_INVALID, "Expected a nonempty audit string", field)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        site = node.arguments[0]
        name = _resolved(site)
        if not name:
            continue
        owners = seen.setdefault(name, set())
        level = coverage(owners, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.layout_property_audit.duplicate", "Repeated layout audit property", site)
        owners.add(region)
