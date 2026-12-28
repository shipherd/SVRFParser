"""Gate capacitance coupling defaults and per-gate overrides."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "EXTRACT", "CGATE")}
_MODES = {"CENTER", "GATEENDS"}
_KEYS = _MODES | {"ALL", "COUPLING"}


def _name_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
        if (p.tokens[end-1].end_offset == p.tokens[end].offset
                and p.tokens[end].end_offset != p.tokens[end+1].offset):
            break
        end += 2
    return end


def _boundary(p, i, *, required=False):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        return False
    if p._field_definition(i) or t.type == T.IDENT and end == i+1 and p._field_starts_statement(i):
        return True
    if not next_field_infix(p, i):
        return False
    # A required selector or mode can precede a complete prefix operation.
    if required and p._field_starts_statement(end):
        right = atom_end(p, p._next_non_newline_index(end+1))
        if (right is not None and p._segmenter.can_start_expression_token(p.tokens[right])
                and not p._field_definition(right) and not p._field_starts_statement(right)):
            return False
    return True


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _gate(p, i):
    if p.tokens[i].type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a gate layer name")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified gate layer name")
    for j in range(i, end, 2):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated gate layer name")
    p.pos = end
    if end == i+1 and p.tokens[i].type == T.STRING:
        return p._finish_node(ast.StringLiteral(p.tokens[i].value), i)
    return p._finish_node(ast.TraceName("".join(t.raw for t in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    while not _boundary(p, i, required=not args):
        if head(p, i, _KEYS):
            if not args and p.tokens[i].value == "ALL":
                p.pos = i + 1
                args.append(p._finish_node(ast.GeometryOption("ALL", []), i))
                i = p._next_non_newline_index()
            break
        args.append(_gate(p, i))
        i = p._next_non_newline_index()
    if not args:
        _issue(p, i, "Expected ALL or a gate layer name")
    if head(p, i, {"COUPLING"}) and not next_field_infix(p, i):
        j = p._next_non_newline_index(i+1)
        if not head(p, j, _MODES) or _boundary(p, j, required=True):
            _issue(p, j, "Expected CENTER or GATEENDS after COUPLING")
        p.pos = j + 1
        mode = p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j)
        args.append(p._finish_node(ast.GeometryOption("COUPLING", [mode]), i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in PEX EXTRACT CGATE")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for arg in node.arguments:
        if isinstance(arg, ast.StringLiteral) and not arg.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty gate layer name", arg)


def finish(v, statements):
    seen = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        for arg in node.arguments:
            if isinstance(arg, ast.GeometryOption):
                if arg.kind == "COUPLING":
                    break
                key = None  # The default does not claim any named selector, even "ALL".
            else:
                key = ascii_name_key(arg.name if isinstance(arg, ast.TraceName) else arg.value)
                if not key:
                    continue
            owners = seen.setdefault(key, set())
            if level := coverage(owners, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.duplicate_cgate", "Repeated PEX EXTRACT CGATE selector", arg)
            owners.add(region)
