"""Resistance dimension selectors for DSPF output."""

from . import ast, pex_netlist, rectangles
from .drc_print import _postfix, _statement
from .exceptions import ParseError
from .layout_cell_lists import name_value
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_slots import _name
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {(*pex_netlist.NETLIST, "EMIR_RES")}
_EXPECTED = "Expected ALL or a layer name in PEX NETLIST EMIR_RES"
_MIXED = "ALL must be the only selector in PEX NETLIST EMIR_RES"


def _boundary(p, i, *, after_all=False):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        op = _name_end(p, i)
        if p.tokens[op].raw in {":", "::"}:
            return False
        if _statement(p, i):
            return True
    elif t.raw == "(":
        op = atom_end(p, i)
    else:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
    if (op is None or p.tokens[op].type != T.IDENT or p.tokens[op+1].raw in {":", "::"}
            or p._field_definition(op)):
        return False
    if _postfix(p, op):
        return True
    if p.tokens[op].value == "RECTANGLE":
        return rectangles.postfix(p, op+1)
    config = p._segmenter.config
    kind, words, end = p._segmenter.expression_head(op)
    if words == ("NOT", "RECTANGLE"):
        return rectangles.postfix(p, end)
    left = p._next_non_newline_index(end if kind else op+1)
    if (kind in {"selection", "width", "neighbor"}
            or words in {("NOT", "ANGLE"), ("WITH", "AREA"), ("WITH", "LENGTH")}):
        return p.tokens[left].raw in config.comparison_symbols
    if words != ("WITH", "EDGE"):
        if t.raw == "(":
            return p.tokens[op].value in config.infix_words
        if not next_field_infix(p, i):
            return False
    # Count inputs after the complete head. A count-based AND only needs one.
    if not p._field_starts_statement(op) or _statement(p, left):
        return True
    right = atom_end(p, left)
    if right is None:
        return True
    if p.tokens[op].value == "AND" and p.tokens[right].raw in config.comparison_symbols:
        return False
    # An integer layer number or a name after ALL cannot extend the selector list.
    starts_list = t.raw.isdecimal() if t.type == T.NUMBER else after_all
    if starts_list and not kind and p.tokens[op].value in config.prefix_boolean_ops:
        return True
    return atom_end(p, right) is None or _statement(p, right) or head(p, right, config.modifier_starters)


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
    start = p._cur()
    p.pos = end
    args = []
    while not _boundary(p, i := p._next_non_newline_index()):
        if head(p, i, {"ALL"}):
            if args:
                _issue(p, i, _MIXED)
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption("ALL", []), i))
            i = p._next_non_newline_index()
            if not _boundary(p, i, after_all=True):
                _issue(p, i, _MIXED)
            break
        if p.tokens[i].type not in {T.IDENT, T.STRING}:
            _issue(p, i, _EXPECTED)
        end = _name_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Incomplete qualified layer name")
        for j in range(i, end, 2):
            token = p.tokens[j]
            if token.type == T.STRING and not closed_string(token.raw):
                _issue(p, j, "Unterminated layer name")
            if token.type == T.IDENT and "?" in token.raw:
                _issue(p, j, "Quote wildcard names")
        args.append(_name(p, i, end))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        literal = isinstance(arg, ast.GeometryOption) or "*" in name_value(arg)
        yield ("literal" if literal else "layer"), arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", _EXPECTED, node)
    for role, arg in fields(node):
        if isinstance(arg, ast.GeometryOption):
            continue
        name = name_value(arg)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
        elif not isinstance(arg, ast.StringLiteral):
            v.error("semantic.directive.invalid_value", "Quote the entire layer pattern", arg)


def finish(v, statements):
    seen, outputs, dspf, conly = set(), set(), set(), set()
    requests = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in HEADS:
            if level := coverage(seen, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.duplicate_emir_res", "Repeated PEX NETLIST EMIR_RES", node)
            seen.add(region)
            requests.append((node, region))
        elif words == pex_netlist.NETLIST and isinstance(args[0], ast.AstNode):
            # An optional model precedes the filename and format.
            fmt = args[2 if isinstance(args[0], ast.GeometryOption) else 1]
            outputs.add(region)
            if fmt.kind == "DSPF":
                dspf.add(region)
        elif words == ("PEX", "XCELL") and any(opt.kind == "CONLY" for opt in args[1:]):
            conly.add(region)

    for node, region in requests:
        if level := coverage_excluding(outputs, dspf, region):
            (v.error if level == 2 else v.warning)(
                "semantic.pex.emir_res_format", "PEX NETLIST EMIR_RES requires DSPF output", node)
        if coverage(conly, region):
            v.warning("semantic.pex.emir_res_conly", "PCDEF CONLY overrides PEX NETLIST EMIR_RES", node)
