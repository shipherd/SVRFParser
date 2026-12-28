"""Supply net names and physical ground regions."""

from . import ast, capacitance
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .offgrid import layer_type
from .pex_slots import _name as _layer, _prefix_operation
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


GROUND = ("PEX", "GROUND")
POWER = ("PEX", "POWER")
GROUND_LAYER = (*GROUND, "LAYER")
HEADS = {GROUND, POWER, GROUND_LAYER}
_MODES = {"LAYOUT", "SOURCE"}
_STRAY = {"STRAY"}


def _name_end(p, i):
    # A '?' may be a separate token or part of the preceding identifier.
    end = i + 1
    while True:
        prev, token = p.tokens[end-1], p.tokens[end]
        if token.raw in {":", "::"}:
            part = p.tokens[end+1]
            if (part.type not in NAME_PART_TYPES and part.raw != "?"
                    or prev.end_offset == token.offset and token.end_offset != part.offset):
                break
            end += 2
        elif (prev.end_offset == token.offset and prev.type != T.STRING
              and (token.raw == "?" or prev.raw.endswith("?") and token.type in {T.IDENT, T.NUMBER})):
            end += 1
        else:
            break
    return end


def _statement_head(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i))


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return False
    if p.tokens[i+1].raw in {":", "::"} and p.tokens[_name_end(p, i)].raw in {":", "::"}:
        return False
    if p._field_definition(i):
        return True
    # LAYOUT and SOURCE also begin commands. Only a complete head wins.
    if head(p, i, _MODES):
        hit = match_tokens(p.tokens, i)
        if hit and p.tokens[hit[1]].raw not in {":", "::"} and not p._field_definition(hit[1]-1):
            return True
        return next_field_infix(p, i)
    if _statement_head(p, i):
        return True
    if not next_field_infix(p, i):
        return False
    op = atom_end(p, i)
    return _statement_head(p, p._next_non_newline_index(op+1)) or not _prefix_operation(p, op)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES or p.tokens[end].raw == "?":
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    token = p.tokens[i]
    raise ParseError(message, token.line, token.col, token, recovery_end=end, recovery_limit=end)


def _name(p, i, layers):
    token = p.tokens[i]
    if layers:
        if token.type not in {T.IDENT, T.STRING} or head(p, i, _STRAY):
            _issue(p, i, "Expected a ground layer name")
    elif (token.type not in NAME_PART_TYPES and token.raw != "?") or head(p, i, _MODES):
        _issue(p, i, "Expected a supply net name")
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    for j in range(i, end):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _issue(p, j, "Unterminated name")
        if layers and part.type != T.STRING and "?" in part.raw:
            _issue(p, j, "Quote wildcard layer names")
    if layers or token.type == T.STRING and end == i+1:
        return _layer(p, i, end)
    p.pos = end
    return p._finish_node(ast.TraceName("".join(t.raw for t in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    # The longest head may have consumed the prefix of LAYER::net.
    if tuple(words) == GROUND_LAYER and (p.tokens[end].raw in {":", "::"} or p._field_definition(end-1)):
        words, end = words[:-1], end - 1
    p.pos = end
    layers = tuple(words) == GROUND_LAYER
    args = []
    i = p._next_non_newline_index()
    if head(p, i, _STRAY if layers else _MODES) and not _boundary(p, i):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
        i = p._next_non_newline_index()
    start_names = len(args)
    while not _boundary(p, i):
        args.append(_name(p, i, layers))
        i = p._next_non_newline_index()
    if len(args) == start_names:
        _issue(p, i, "Expected a ground layer name" if layers else "Expected a supply net name")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    layers = tuple(node.keywords) == GROUND_LAYER
    for arg in node.arguments:
        yield ("layer" if layers and not isinstance(arg, ast.GeometryOption) else "literal"), arg


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def validate(v, node, scope):
    for role, arg in fields(node):
        if isinstance(arg, ast.GeometryOption):
            continue
        name = _text(arg)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
            if layer_type(v, scope, arg) in {"edge", "error", "invalid"}:
                v.error("semantic.pex.polygon", "Expected a polygon layer", arg)


def finish(v, statements):
    paths, primaries, capacitors, uses = set(), set(), {}, []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == ("SOURCE", "PATH") and args and isinstance(args[0], str) and args[0]:
            paths.add(region)
        elif (words == ("SOURCE", "PRIMARY") and args
              and isinstance(args[0], (ast.StringLiteral, ast.TraceName)) and _text(args[0])):
            primaries.add(region)
        elif words in capacitance.HEADS and certain:
            for _, arg in capacitance.fields(node):
                capacitors.setdefault(ascii_name_key(_text(arg)), set()).add(region)
        elif words in HEADS and args and isinstance(args[0], ast.AstNode) and (
                words == GROUND_LAYER or isinstance(args[0], ast.GeometryOption) and args[0].kind == "SOURCE"):
            uses.append((node, region, certain))

    for node, region, certain in uses:
        if tuple(node.keywords) != GROUND_LAYER:
            level = min(coverage(paths, region), coverage(primaries, region))
            if level < 2:
                (v.error if certain and not level else v.warning)(
                    "semantic.pex.supply_source", "SOURCE requires SOURCE PATH and SOURCE PRIMARY", node.arguments[0])
            continue
        for role, arg in fields(node):
            if role == "layer" and (name := _text(arg)):
                level = coverage(capacitors.get(ascii_name_key(name), ()), region)
                if level:
                    (v.error if certain and level == 2 else v.warning)(
                        "semantic.pex.ground_capacitance", "Ground layer used in a capacitance rule", arg)
