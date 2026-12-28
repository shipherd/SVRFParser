"""Additive input exclusions for original layers and layout cells."""

from . import ast, layer_fields
from .command_dictionary import layout_system_contract
from .measurement_fields import atom_end, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .preprocessor_guards import configuration_rows, coverage_excluding
from .rule_groups import closed_string
from .semantic_original_layers import require_original
from .tokens import TokenType as T


CELL = ("EXCLUDE", "CELL")
HEADS = {CELL, ("EXCLUDE", "ACUTE"), ("EXCLUDE", "ANGLED"), ("EXCLUDE", "OFFGRID"), ("EXCLUDE", "SKEW")}


def _wrapped_name(p, i, cells):
    # A line comment may precede a qualifier, even after a command word.
    # A line ending *after* a qualifier is still a dangling name.
    if (p.tokens[i].type not in {T.IDENT, T.STRING}
            or p.tokens[p._next_non_newline_index(i+1)].raw not in {":", "::"}):
        return None
    end = atom_end(p, i)
    if (end is None or p.tokens[end-1].line == p.tokens[i].line
            or p._field_definition(i) or next_field_infix(p, i)):
        return None
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.NEWLINE and p.tokens[j-1].raw in {":", "::"}:
            layer_fields.issue(p, j-1, "Incomplete qualified name")
        if part.type == T.STRING and not closed_string(part.raw):
            layer_fields.issue(p, j, "Unterminated name")
        if part.type == T.IDENT and "?" in part.raw:
            layer_fields.issue(p, j, "Quote wildcard names")
    p.pos = end
    if cells:
        return p._finish_node(ast.TraceName("".join(t.raw for t in p.tokens[i:end] if t.type != T.NEWLINE)), i)
    name = name_from_span(p.tokens, i, end)
    return p._finish_node(ast.LayerRef(spelled_name(p.tokens, i, end, name)), i)


def _cell(p, i):
    t = p.tokens[i]
    if t.raw == "*":
        layer_fields.issue(p, i, "Quote cell name wildcards")
    if t.type not in NAME_PART_TYPES and t.raw != "$":
        layer_fields.issue(p, i, "Expected a cell name")
    if t.type == T.STRING or t.type == T.IDENT and p.tokens[i+1].raw in {":", "::"}:
        return layer_fields.operand(p, i, tag=True)
    # Compact cell names and variables are literal, even when entirely numeric.
    end = p._compact_field_end(i)
    if t.raw == "$" and (end == i+1 or p.tokens[i+1].raw == "{" and not any(
            part.raw == "}" for part in p.tokens[i+2:end])):
        layer_fields.issue(p, i, "Incomplete cell variable")
    for j in range(i, end):
        if p.tokens[j].raw == "*":
            layer_fields.issue(p, j, "Quote cell name wildcards")
    if p.tokens[end-1].raw in {":", "::"}:
        layer_fields.issue(p, end-1, "Incomplete qualified cell name")
    p.pos = end
    return p._finish_node(ast.TraceName("".join(token.raw for token in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    cells = tuple(words) == CELL
    args = []
    while True:
        i = p._next_non_newline_index()
        if wrapped := _wrapped_name(p, i, cells):
            args.append(wrapped)
        elif layer_fields.boundary(p, i):
            break
        elif cells:
            args.append(_cell(p, i))
        else:
            if p.tokens[i].type not in {T.IDENT, T.STRING}:
                layer_fields.issue(p, i, "Expected an original layer name")
            args.append(layer_fields.operand(p, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    role = "literal" if tuple(node.keywords) == CELL else "layer"
    for arg in node.arguments:
        yield role, arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected an exclusion name", node)
    for role, arg in fields(node):
        name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
            require_original(v, arg, scope, "semantic.input_exclusions.original_layer",
                             "Layer exclusion requires an original input layer")


def finish(v, statements):
    unsupported, other, cells = set(), set(), []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        if node.keywords[:2] == ["LAYOUT", "SYSTEM"]:
            values = node.keywords[2:] + node.arguments
            blocked = certain and layout_system_contract(values) is None and values[0] in {"ASCII", "SPICE"}
            (unsupported if blocked else other).add(region)
        elif certain and tuple(node.keywords) == CELL and node.arguments:
            cells.append((node, region))
    for node, region in cells:
        level = coverage_excluding(unsupported, other, region)
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.input_exclusions.layout", "EXCLUDE CELL is unavailable for this layout format", node)
