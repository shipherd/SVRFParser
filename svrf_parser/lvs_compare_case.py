"""LVS comparison switches and ordered case-sensitive fields."""

from . import ast
from .exceptions import ParseError
from .layout_input_layers import _postfix, _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import compatible, configuration_rows, coverage, coverage_excluding
from .rule_groups import closed_string
from .semantic_directive_contracts import LVS_COMPARE_CASE_CONTRACT
from .tokens import TokenType as T


_COMPARE = ("LVS", "COMPARE", "CASE")
HEADS = {_COMPARE}
_STRICT = _COMPARE + ("STRICT", "YES")
_LAYOUT = ("LAYOUT", "CASE", "YES")
_SOURCE = ("SOURCE", "CASE", "YES")
_RANK = {name: i for i, name in enumerate(LVS_COMPARE_CASE_CONTRACT.ordered_values["fields"], 1)}
_FULL = {("YES",), tuple(_RANK)}
_SWITCHES = {"YES", "NO"}
_KEYS = _SWITCHES.union(_RANK)


def _field_end(p, i):
    # A qualified name is one invalid selector, even across whitespace.
    if p.tokens[i].type in NAME_PART_TYPES:
        while p.tokens[sep := p._next_non_newline_index(i+1)].raw in {":", "::"}:
            part = p._next_non_newline_index(sep+1)
            if p.tokens[part].type not in NAME_PART_TYPES:
                return sep+1
            if p.tokens[sep].end_offset != p.tokens[part].offset:
                if p._field_definition(part):
                    if part != sep+1:
                        return sep+1
                elif p._field_starts_statement(part) or part != sep+1 and next_field_infix(p, part):
                    return sep+1
            i = part
    return i+1 if p.tokens[i].type == T.STRING else p._compact_field_end(i, path=True)


def _prefix(p, op):
    if p.tokens[op].value == "NOT":
        measure = p._next_non_newline_index(op+1)
        if head(p, measure, p._segmenter.config.measurement_ops) or p._segmenter.expression_head(op)[0] == "width":
            return not _postfix(p, measure)
    return _prefix_operation(p, op)


def parse(p, words, end):
    node = ast.Directive(words, **p._loc(p._cur()))
    p.pos = end
    sites = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
            break
        if t.raw == "(":
            end = atom_end(p, i)
            if end is not None and (head(p, end, p._segmenter.config.infix_words) or _postfix(p, end)):
                break
            end = end or i + 1
            raise ParseError("Unexpected group in LVS COMPARE CASE", t.line, t.col, t,
                             recovery_end=end, recovery_limit=end)
        if t.raw == "[":
            p.pos = i
            reject_bracket_field(p, "LVS COMPARE CASE")

        end = _field_end(p, i)
        key = t.type == T.IDENT and end == i + 1 and t.value in _KEYS
        # A dangling qualifier must not join a bad field to the next definition.
        if p.tokens[end - 1].raw not in {":", "::"}:
            if p._field_definition(i):
                break
            if not key and t.type == T.IDENT and end == i + 1 and p._field_starts_statement(i):
                break
            if (not key or sites) and t.type in NAME_PART_TYPES:
                if _postfix(p, end) or next_field_infix(p, i) and not (key and _prefix(p, end)):
                    break
        for part in p.tokens[i:end]:
            if part.type == T.STRING and not closed_string(part.raw):
                raise ParseError("Unterminated quoted field", part.line, part.col, part,
                                 recovery_end=end, recovery_limit=end)
        p.pos = end
        # Keep flat selector strings for LVS consumers. Retain quotes and qualifiers
        # on invalid fields so they cannot accidentally turn on case sensitivity.
        value = t.value if key else "".join(token.raw for token in p.tokens[i:end] if token.type != T.NEWLINE)
        node.arguments.append(value)
        sites.append(p._finish_node(ast.TraceName(value), i))
    node._argument_sites = tuple(sites)
    return node


def validate(v, node, scope):
    args = node.arguments
    if not args:
        v.error("semantic.directive.missing_argument", "Expected an LVS comparison setting", node)
        return
    if args[0] in _SWITCHES:
        if len(args) > 1:
            v.error("semantic.directive.argument_shape", "YES and NO must stand alone", node.argument_site(1))
        return
    last = 0
    for i, field in enumerate(args):
        rank = _RANK.get(field, 0)
        if rank <= last:
            v.error("semantic.directive.invalid_value", "Invalid or out-of-order LVS comparison selector",
                    node.argument_site(i))
            return
        last = rank


def finish(v, statements):
    possible = {key: set() for key in (_STRICT, _LAYOUT, _SOURCE)}
    enabled = {key: set() for key in possible}
    comparisons = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words == _COMPARE and tuple(node.arguments) in _FULL:
            comparisons.append((node, region, certain))
        elif words in possible and not node.arguments:
            possible[words].add(region)
            if certain:
                enabled[words].add(region)

    for node, region, certain in comparisons:
        if not any(coverage_excluding(possible[_STRICT], enabled[side], region)
                   for side in (_LAYOUT, _SOURCE)):
            continue
        # Opposite arms can each supply one input without ever supplying both.
        definite = certain and coverage(enabled[_STRICT], region) == 2 and not any(
            compatible(layout, region) and coverage(possible[_SOURCE], region, within=layout)
            for layout in possible[_LAYOUT])
        (v.error if definite else v.warning)(
            "semantic.lvs_compare_case.strict",
            "Strict LVS comparison requires LAYOUT CASE YES and SOURCE CASE YES", node)
