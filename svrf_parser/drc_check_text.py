"""DRC and ERC check text selection and optional output file."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .lvs_insert_text import _postfix
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_netlist_files import _missing_env_name
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("DRC", "CHECK", "TEXT"), ("ERC", "CHECK", "TEXT")}
_MODES = {"COMMENTS", "ALL", "RFI", "NONE"}


def _boundary(p, i):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES and t.raw != "(":
        return directive_scalars.boundary(p, i)
    if t.type in {T.IDENT, T.NUMBER}:
        end = p._compact_field_end(i, path=True)
        # Do not let name lookahead complete a broken path with the next definition.
        if (p.tokens[end-1].raw in {":", "::"} and
                (p.tokens[end].type != T.STRING or p.tokens[end-1].end_offset != p.tokens[end].offset)):
            return False
        if end > i+1 and p.tokens[i+1].raw not in {":", "::"}:
            return p._field_definition(i)
        if end == i+1 and t.type == T.IDENT and p._field_starts_statement(i):
            return True
    op = atom_end(p, i)
    if op is None or p.tokens[op].type != T.IDENT or p._compact_field_end(op, path=True) != op+1:
        return p._field_definition(i)
    # Look past the complete operator before deciding whether it needs a left input.
    if head(p, op, {"NOT", "WITH", "NET"}):
        kind, words, end = p._segmenter.expression_head(op)
        if kind in {"selection", "width"} or words == ("NOT", "ANGLE"):
            return p.tokens[p._next_non_newline_index(end)].raw in p._segmenter.config.comparison_symbols
        if kind == "net":
            return not _prefix_operation(p, op)
    if t.raw == "(" and not head(p, op, {"COPY"}):
        return p._segmenter.infix_after_input(op)
    if next_field_infix(p, i):
        return not _prefix_operation(p, op)
    return _postfix(p, op) or directive_scalars.boundary(p, i)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end+1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    args = node.arguments
    i = p._next_non_newline_index()
    # Only a complete, unquoted word is a mode, never the start of a path.
    while True:
        if _boundary(p, i):
            return node
        if not head(p, i, _MODES) or p._compact_field_end(i, path=True) != i+1:
            break
        mode = p.tokens[i].value
        if args and (args[-1].kind not in {"COMMENTS", "ALL"} or mode != "RFI"):
            _issue(p, i, "Unexpected CHECK TEXT option")
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption(mode, []), i))
        i = p._next_non_newline_index()
    if not args and words[0] == "ERC":
        _issue(p, i, "Expected an ERC CHECK TEXT option before the filename")
    if p.tokens[i].type in {T.IDENT, T.NUMBER}:
        last = p._compact_field_end(i, path=True)-1
        if p.tokens[last].raw in {":", "::"}:
            _issue(p, last, "Incomplete CHECK TEXT filename")
    quoted = p.tokens[i].type == T.STRING
    if quoted and not closed_string(p.tokens[i].raw):
        _issue(p, i, "Unterminated CHECK TEXT filename")
    value = p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected a CHECK TEXT filename")
    name = ast.StringLiteral(str(value)) if quoted else ast.TraceName(value)
    args.append(p._finish_node(name, i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after CHECK TEXT filename")
    return node


def validate(v, node, scope):
    if not node.arguments:
        expected = "an option or filename" if node.keywords[0] == "DRC" else "an option"
        v.error("semantic.directive.missing_argument", "CHECK TEXT requires " + expected, node)
    elif isinstance(name := node.arguments[-1], (ast.StringLiteral, ast.TraceName)):
        path = name.value if isinstance(name, ast.StringLiteral) else name.name
        if not path:
            v.error("semantic.directive.invalid_value", "Expected a nonempty CHECK TEXT filename", name)
        elif _missing_env_name(path):
            v.error("semantic.directive.invalid_value", "Expected an environment variable name in CHECK TEXT filename", name)


def finish(v, statements):
    seen = {key: set() for key in HEADS}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        owners = seen.get(tuple(node.keywords))
        if owners is None:
            continue
        level = coverage(owners, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.results.duplicate", "Repeated " + " ".join(node.keywords), node)
        owners.add(region)
