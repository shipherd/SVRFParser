"""DFM YS AUTOSTART references a TVF declaration, not executable Tcl."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T
from .tvf_procedures import Procedures


HEADS = {("DFM", "YS", "AUTOSTART")}


def _absolute(p, i):
    # A separate ::proc starts a Tcl name, not a suffix of the previous field.
    t = p.tokens[i]
    return (t.raw == "::" and (p.tokens[i-1].type == T.NEWLINE or p.tokens[i-1].end_offset != t.offset)
            and t.end_offset == p.tokens[i+1].offset and p.tokens[i+1].type in NAME_PART_TYPES)


def _name_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and not _absolute(p, end):
        separator = p.tokens[end]
        if (p.tokens[end+1].type not in NAME_PART_TYPES or
                p.tokens[end-1].end_offset == separator.offset and separator.end_offset != p.tokens[end+1].offset):
            break
        end += 2
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return False
    # General definition lookahead can join a broken qualifier to the next row.
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"} or p.tokens[p._next_non_newline_index(end)].raw == "::":
        return False
    return (p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and end == i + 1 and p._field_starts_statement(i))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    while not _boundary(p, i := p._next_non_newline_index()):
        first = i + 1 if args and _absolute(p, i) else i
        if p.tokens[first].type not in NAME_PART_TYPES:
            _issue(p, i, "Expected a name in DFM YS AUTOSTART")
        end = _name_end(p, first)
        if p.tokens[end].raw in {":", "::"} and not _absolute(p, end):
            _issue(p, end, "Incomplete qualified name")
        quoted = False
        for j in range(first, end, 2):
            if p.tokens[j].type == T.STRING:
                if not closed_string(p.tokens[j].raw):
                    _issue(p, j, "Unterminated quoted name")
                quoted = True
        p.pos = end
        name = name_from_span(p.tokens, i, end, preserve_case=True)
        args.append(p._finish_node(ast.StringLiteral(name) if quoted else ast.TraceName(name), i))
    return ast.Directive(words, args, **p._loc(start))


def _text(arg):
    return arg.name if isinstance(arg, ast.TraceName) else arg.value


def validate(v, node, scope):
    if len(node.arguments) < 2:
        v.error("semantic.directive.missing_argument", "Expected a TVF function and at least one Tcl procedure", node)
        return
    for arg in node.arguments:
        if not _text(arg):
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)


def finish(v, statements):
    declared, possible, uses, libraries = {}, {}, [], {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or len(node.arguments) < 2:
            continue
        words = tuple(node.keywords)
        if words == ("TVF", "FUNCTION"):
            # The optional return kind precedes the name.
            key = ascii_name_key(node.arguments[-2])
            (declared if certain else possible).setdefault(key, set()).add(region)
            libraries.setdefault(key, Procedures()).declare(node.arguments[-1], region, certain)
        elif words in HEADS:
            uses.append((node.arguments, region, certain))
    for args, region, certain in uses:
        site = args[0]
        key = ascii_name_key(_text(site))
        if key and (level := coverage(declared.get(key, ()), region)) < 2:
            definite = certain and not level and not coverage(possible.get(key, ()), region)
            (v.error if definite else v.warning)(
                "semantic.dfm.ys_autostart_function", "DFM YS AUTOSTART requires a matching TVF FUNCTION", site)
        elif key:
            for proc in args[1:]:
                libraries[key].check(v, proc, _text(proc), region, certain)
