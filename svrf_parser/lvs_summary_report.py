"""LVS summary output and its optional Query Server script."""

from . import ast, pin_reports
from .exceptions import ParseError
from .measurement_fields import next_field_infix
from .preprocessor_guards import configuration_rows, coverage, guarded_fields
from .rule_groups import closed_string
from .tokens import TokenType as T


HEAD = ("LVS", "SUMMARY", "REPORT")
HEADS = {HEAD}


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        return p._segmenter.starts_infix_line(i)
    if t.raw == "[":
        nxt = p.tokens[p._next_non_newline_index(i+1)]
        return nxt.type == T.IDENT and nxt.value == "PROPERTY"
    return (p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p._compact_field_end(i, path=True) == i+1
            and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _script(p, i):
    # The lexer skips block comments. Recover the whole wrapper, not just the
    # two bracket tokens, and leave Tcl quoting and nested commands intact.
    if p.tokens[i+1].raw != "]":
        _issue(p, i, "Expected a comment-wrapped query script")
    text = p._verbatim_tokens(i, i+2)
    body = text[3:-3].strip(" \t\f")
    if (not text.startswith("[/*") or not text.endswith("*/]") or text.find("*/", 3) != len(text)-3
            or not body.strip(" \t\f\r\n") or body[0] not in "\r\n" or body[-1] not in "\r\n"):
        _issue(p, i, "Expected a query script on separate lines inside [/* and */]")
    p.pos = i+2
    return p._finish_node(ast.OperationClause(text), i)


def parse(p, words, end):
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    if _boundary(p, i):
        return node
    quoted = p.tokens[i].type == T.STRING
    if quoted and not closed_string(p.tokens[i].raw):
        _issue(p, i, "Unterminated summary filename")
    value = p._literal_field(path=True)
    if value is None:
        _issue(p, i, "Expected an LVS summary filename")
    name = ast.StringLiteral(str(value)) if quoted else ast.TraceName(value)
    node.arguments.append(p._finish_node(name, i))
    i = p._next_non_newline_index()
    if p.tokens[i].raw == "[" and not _boundary(p, i):
        node.arguments.append(_script(p, i))
        i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after LVS SUMMARY REPORT")
    return node


def _has_filename(node):
    return bool(node.arguments) and not (isinstance(node.arguments[0], ast.StringLiteral) and not node.arguments[0].value)


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an LVS summary filename", node)
    elif not _has_filename(node):
        v.error("semantic.directive.invalid_value", "Expected a nonempty LVS summary filename", node.arguments[0])


def finish(v, statements):
    guards = v.symbol_table.guards
    queries, possible, seen = set(), set(), set()
    reports = []
    for node, region, certain in configuration_rows(statements, guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == pin_reports.SVDB and node.arguments and node.arguments[0].value:
            for flag, arm in guarded_fields(node.arguments[1:], guards, region):
                if flag.kind == "QUERY":
                    possible.add(arm)
                    if certain:
                        queries.add(arm)
        elif words == HEAD and _has_filename(node):
            reports.append((node, region, certain))
    for node, region, certain in reports:
        if coverage(queries, region) < 2:
            report = v.error if certain and not coverage(possible, region) else v.warning
            report("semantic.lvs_summary.missing_query", "LVS SUMMARY REPORT requires MASK SVDB DIRECTORY with QUERY", node)
        if certain:
            level = coverage(seen, region)
            if level:
                (v.error if level == 2 else v.warning)(
                    "semantic.results.duplicate", "LVS SUMMARY REPORT can be specified only once", node)
            seen.add(region)
