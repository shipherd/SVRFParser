"""Inductance exclusions for named physical layers."""

from . import ast, pex_layer_map
from .layout_cell_lists import name_value
from .layout_inputs import SYSTEMS
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import ascii_name_key, name_from_span, spelled_name
from .pex_net_selectors import _boundary, _issue, _name_end
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "IGNORE", "INDUCTANCE")}
_GLOBAL = {"GLOBAL"}


def _statement_head(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i))


def _before_prefix(p, i):
    # The first required layer can precede a complete prefix operation (A AND B C).
    if (p.tokens[i].type not in {T.IDENT, T.STRING} or p._field_definition(i)
            or _statement_head(p, i) or not next_field_infix(p, i)):
        return False
    op = atom_end(p, i)
    left = p._next_non_newline_index(op+1)
    right = atom_end(p, left)
    return (p._field_starts_statement(op) and not _statement_head(p, left) and right is not None
            and p._segmenter.can_start_expression_token(p.tokens[right])
            and not p._field_definition(right) and not p._field_starts_statement(right))


def _layer(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or head(p, i, _GLOBAL):
        _issue(p, i, "Expected a layer name in PEX IGNORE INDUCTANCE")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified layer name")
    for j in range(i, end, 2):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _issue(p, j, "Unterminated layer name")
        if part.type == T.IDENT and "?" in part.raw:
            _issue(p, j, "Quote wildcard layer names")
    p.pos = end
    if t.type == T.STRING and end == i+1:
        value = ast.StringLiteral(t.value)
    else:
        value = ast.LayerRef(spelled_name(p.tokens, i, end, name_from_span(p.tokens, i, end)))
    return p._finish_node(value, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if head(p, i, _GLOBAL) and not _boundary(p, i):
        p.pos = i+1
        args.append(p._finish_node(ast.GeometryOption("GLOBAL", []), i))
        i = p._next_non_newline_index()
    if _boundary(p, i) and not _before_prefix(p, i):
        _issue(p, i, "Expected a layer name in PEX IGNORE INDUCTANCE")
    args.append(_layer(p, i))
    while not _boundary(p, i := p._next_non_newline_index()):
        args.append(_layer(p, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if not isinstance(arg, ast.GeometryOption):
            yield "layer", arg


def validate(v, node, scope):
    for _, arg in fields(node):
        name = name_value(arg)
        if name:
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
        else:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", arg)


class _Providers:
    def __init__(self):
        self.certain = set()
        self.conditional = set()

    def add(self, region, certain):
        (self.certain if certain else self.conditional).add(region)

    def level(self, region):
        return coverage(self.certain, region) or int(bool(coverage(self.conditional, region)))


def finish(v, statements):
    maps, uses = {}, []
    elayer, lefdef = _Providers(), _Providers()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in HEADS:
            uses.append((node, region, certain))
        elif words in pex_layer_map.HEADS:
            for role, arg in pex_layer_map.fields(node):
                if role == "layer":
                    key = ascii_name_key(name_value(arg))
                    maps.setdefault(key, _Providers()).add(region, certain)
        elif words == ("PEX", "ELAYER") and args:
            elayer.add(region, certain)
        elif words[:2] in SYSTEMS:
            values = node.keywords[2:] + args
            if len(values) == 1 and type(values[0]) is str and values[0] == "LEFDEF":
                lefdef.add(region, certain)

    for node, region, certain in uses:
        for providers, code, source in ((elayer, "elayer_conflict", "PEX ELAYER"),
                                        (lefdef, "lefdef_conflict", "LEFDEF input")):
            if level := providers.level(region):
                report = v.error if certain and level == 2 else v.warning
                report("semantic.pex." + code, "PEX IGNORE INDUCTANCE conflicts with " + source, node)
        if not isinstance(node.arguments[0], ast.GeometryOption):
            continue
        for _, arg in fields(node):
            name = name_value(arg)
            if not name:
                continue
            mapping = maps.get(ascii_name_key(name))
            level = mapping.level(region) if mapping else 0
            if level < 2:
                report = v.error if certain and not level else v.warning
                report("semantic.pex.required_mapping", "GLOBAL requires a physical layer in PEX MAP", arg)
