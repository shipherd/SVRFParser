"""PEX report files, naming modes and coupling capacitance controls."""

from . import ast, directive_scalars
from .command_dictionary import match_selector_command, match_tokens
from .exceptions import ParseError
from .layout_inputs import SOURCE_PRIMARY
from .measurement_fields import atom_end, head, next_field_infix
from .numeric_expression import integral_operand
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T


REPORT = ("PEX", "REPORT")
COUPLING = (*REPORT, "COUPLING", "CAPACITANCE")
HEADS = {REPORT, COUPLING}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES"}
_OPTIONS = {"NUMBER": 1, "SPLIT_NET": 2, "THRESHOLD": 3, "LAYOUT": 4, "SOURCE": 4}


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p._compact_field_end(i, path=True) == i + 1 and p._field_starts_statement(i))


def _bad(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _selector(p, i, choices=_NAMES):
    # A selector spelling can also be the first component of a pathname.
    return head(p, i, choices) and p._compact_field_end(i, path=True) == i + 1


def _reserved(p, i):
    return head(p, i, _OPTIONS) or directive_scalars.reserved(p, i)


def _coupling(p, args):
    previous = 0
    while True:
        i = directive_scalars.peek(p)
        if not head(p, i, _OPTIONS) or next_field_infix(p, i):
            if not directive_scalars.boundary(p, i):
                directive_scalars.issue(p, i, "Unexpected coupling report field")
            return
        key = p.tokens[i].value
        rank = _OPTIONS[key]
        # A complete LAYOUT or SOURCE command owns its first word.
        if rank == 4 and (match_selector_command if previous < rank else match_tokens)(p.tokens, i):
            return
        if rank <= previous:
            directive_scalars.issue(p, i, "Repeated or out-of-order coupling report option")
        previous = rank
        p.pos = i + 1
        values = []
        if key in {"NUMBER", "THRESHOLD"}:
            j = directive_scalars.peek(p)
            if _reserved(p, j):
                directive_scalars.issue(p, i, key + " requires a numeric value")
            values.append(directive_scalars.read(p, j, key, "a numeric value", _reserved))
        args.append(p._finish_node(ast.GeometryOption(key, values), i))


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    # Definition lookahead can join an unfinished qualifier to the next row.
    if p.tokens[i].type in {T.IDENT, T.NUMBER}:
        last = p._compact_field_end(i, path=True) - 1
        if p.tokens[last].raw in {":", "::"}:
            _bad(p, last, "Incomplete report filename")
    if _boundary(p, i):
        return ast.Directive(words, [], **p._loc(start))
    coupling = tuple(words) == COUPLING
    value = None if _selector(p, i, _OPTIONS if coupling else _NAMES) else p._literal_field(path=True)
    if value is None:
        _bad(p, i, "Expected a report filename")
    name = ast.StringLiteral(str(value)) if p.tokens[i].type == T.STRING else ast.TraceName(value)
    args = [p._finish_node(name, i)]
    if coupling:
        _coupling(p, args)
        return ast.Directive(words, args, **p._loc(start))

    i = p._next_non_newline_index()
    if not _selector(p, i):
        _bad(p, i, "Expected LAYOUTNAMES or SOURCENAMES after the report filename")
    p.pos = i + 1
    args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad(p, i, "Unexpected field after PEX REPORT")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption) and arg.arguments:
            yield "scalar", arg.arguments[0]
        else:
            yield "literal", arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a report filename", node)
    elif isinstance(name := node.arguments[0], ast.StringLiteral) and not name.value:
        v.error("semantic.directive.invalid_value", "Expected a nonempty report filename", name)
    for option in node.arguments[1:]:
        if not option.arguments:
            continue
        value, = option.arguments
        v._validate_value(value, scope, context="scalar")
        lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
        x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
        if option.kind == "NUMBER" and x is not None and (
                not 0 <= x <= 2_000_000_000 or not x.is_integer() or not integral_operand(value, lookup)):
            v.error("semantic.directive.invalid_value", "Expected an integer count from 0 to 2000000000", value)


def finish(v, statements):
    primaries, requests = set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == SOURCE_PRIMARY and certain:
            if not isinstance(args[0], ast.StringLiteral) or args[0].value:
                primaries.add(region)
        elif words == REPORT and len(args) == 2 and isinstance(args[1], ast.GeometryOption):
            if args[1].kind == "SOURCENAMES":
                requests.append((args[1], region, certain))

    for site, region, certain in requests:
        level = coverage(primaries, region)
        if level < 2:
            report = v.error if certain and not level else v.warning
            report("semantic.pex.report_source", "SOURCENAMES requires SOURCE PRIMARY", site)
