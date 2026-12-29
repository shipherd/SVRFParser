"""ERC TVF names and their deck-level prerequisites. Tcl stays opaque."""

from . import ast, pin_reports
from .dfm_ys_autostart import _absolute, _boundary as _name_boundary, _name_end, _text
from .exceptions import ParseError
from .measurement_fields import atom_end, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span
from .pex_slots import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage, guarded_fields
from .rule_groups import closed_string
from .tokens import TokenType as T
from .tvf_procedures import Procedures


HEADS = {("ERC", "TVF")}


def _boundary(p, i):
    if p.tokens[i].raw == "[":
        t = p.tokens[p._next_non_newline_index(i + 1)]
        return t.type == T.IDENT and t.value == "PROPERTY"
    return _name_boundary(p, i)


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


def parse(p, words, end) -> ast.Directive:
    node = ast.Directive(words, [], **p._loc(p._cur()))
    p.pos = end
    for index in range(3):
        i = p._next_non_newline_index()
        # Keep the required procedure before a prefix operation, not its left operand.
        if _boundary(p, i) and not (index == 2 and next_field_infix(p, i)
                                    and _prefix_operation(p, atom_end(p, i))):
            return node
        first = i + 1 if index == 2 and _absolute(p, i) else i
        if p.tokens[first].type not in NAME_PART_TYPES:
            _issue(p, i, "Expected a name in ERC TVF")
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
        value = name_from_span(p.tokens, i, end, preserve_case=True)
        name = ast.StringLiteral(value) if quoted else ast.TraceName(value)
        node.arguments.append(p._finish_node(name, i))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after ERC TVF")
    return node


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    if len(node.arguments) < 3:
        v.error("semantic.directive.missing_argument", "Expected a check, TVF function and Tcl procedure", node)
        return
    for arg in node.arguments:
        if not _text(arg):
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)


def finish(v, statements):
    guards = v.symbol_table.guards
    functions, possible, uses = {}, {}, []
    libraries = {}
    cci, possible_cci = set(), set()
    for node, region, certain in configuration_rows(statements, guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == ("TVF", "FUNCTION") and len(args) >= 2:
            # An optional return kind precedes the name.
            key = ascii_name_key(args[-2])
            libraries.setdefault(key, Procedures()).declare(args[-1], region, certain)
            (functions if certain else possible).setdefault(key, set()).add(region)
        elif words == pin_reports.SVDB and args and args[0].value:
            for flag, arm in guarded_fields(args[1:], guards, region):
                if flag.kind == "CCI":
                    (cci if certain else possible_cci).add(arm)
        elif words in HEADS and len(args) == 3 and all(map(_text, args)):
            uses.append((node, region, certain))

    for node, region, certain in uses:
        site = node.arguments[1]
        key = ascii_name_key(_text(site))
        level = coverage(functions.get(key, ()), region)
        if level < 2:
            definite = certain and not level and not coverage(possible.get(key, ()), region)
            (v.error if definite else v.warning)(
                "semantic.erc.tvf_function", "ERC TVF requires a matching TVF FUNCTION", site)
        else:
            proc = node.arguments[2]
            libraries[key].check(v, proc, _text(proc), region, certain)
        level = coverage(cci, region)
        if level < 2:
            definite = certain and not level and not coverage(possible_cci, region)
            (v.error if definite else v.warning)(
                "semantic.erc.missing_cci", "ERC TVF requires MASK SVDB DIRECTORY with CCI", node)
