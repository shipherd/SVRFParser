"""Calibrated PEX names, physical LVS layers and per-layer selectors."""

from . import ast, layer_fields
from .command_dictionary import match_tokens
from .drc_print import _postfix, _statement
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .pex_net_selectors import _name_end
from .preprocessor_guards import compatible, configuration_rows
from .tokens import TokenType as T


HEADS = {("PEX", "MAP")}
_SHORT = {"SHORT"}
_PHOTONIC = {"PHOTONIC"}


def _prefix(p, op):
    # Count operands after the full operation head, e.g. INSIDE EDGE.
    hit = match_tokens(p.tokens, op)
    if not hit and not p._field_starts_statement(op):
        return False
    left = p._next_non_newline_index(hit[1] if hit else op+1)
    if _statement(p, left):
        return False
    right = atom_end(p, left)
    if right is None:
        return False
    if p.tokens[op].value == "AND":
        if p.tokens[p._next_non_newline_index(right)].raw in p._segmenter.config.comparison_symbols:
            return True
        if head(p, right, {"CONNECTED", "LVSCAREFUL"}):
            return False
    return p._segmenter.can_start_expression_token(p.tokens[right]) and not _statement(p, right)


def _boundary(p, i):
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
    if op is None or p.tokens[op].type != T.IDENT:
        return False
    if _postfix(p, op):
        return True
    if t.raw == "(":
        if not head(p, op, p._segmenter.config.infix_words):
            return False
        # Only a single selector can stay with the map before a prefix operation.
        item = p._next_non_newline_index(i+1)
        if p.tokens[item].type not in NAME_PART_TYPES or p._next_non_newline_index(_name_end(p, item)) != op-1:
            return True
    elif not next_field_infix(p, i):
        return False
    return not _prefix(p, op)


def _issue(p, i, message, group=None):
    # Do not resume at an operation or assignment inside a rejected selector.
    end = atom_end(p, group) if group is not None else None
    end = p._next_non_newline_index(end) if end is not None else i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            end = (atom_end(p, end) or end + 1) - 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, *, physical=False, group=None):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or head(p, i, _SHORT) or _boundary(p, i):
        _issue(p, i, "Expected a name in PEX MAP", group)
    return layer_fields.operand(p, i, tag=not physical)


def _selector(p, start):
    i = p._next_non_newline_index(start + 1)
    t = p.tokens[i]
    if head(p, i, _PHOTONIC) and not next_field_infix(p, i):
        p.pos = i + 1
        item = p._finish_node(ast.GeometryOption("PHOTONIC", []), i)
    elif t.type == T.NUMBER and t.raw.isdecimal() and not _boundary(p, i):
        p.pos = i + 1
        item = p._finish_node(ast.NumberLiteral(t.value), i)
    else:
        item = _name(p, i, group=start)
    if not p._take_field_token(T.SYMBOL, ")"):
        _issue(p, p._next_non_newline_index(), "Expected ')' after PEX MAP selector", start)
    return p._finish_node(ast.PercGroup([item]), start)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if head(p, i, _SHORT) and not next_field_infix(p, i):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption("SHORT", []), i))
        i = p._next_non_newline_index()
    args.append(_name(p, i))
    i = p._next_non_newline_index()
    while True:
        args.append(_name(p, i, physical=True))
        i = p._next_non_newline_index()
        if p.tokens[i].raw == "(" and not _boundary(p, i):
            args.append(_selector(p, i))
            i = p._next_non_newline_index()
        if _boundary(p, i):
            break
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    args = node.arguments
    model = int(isinstance(args[0], ast.GeometryOption))
    for i, arg in enumerate(args):
        yield ("literal" if i <= model or isinstance(arg, ast.PercGroup) else "layer"), arg


def _text(arg):
    return arg.value if isinstance(arg, ast.StringLiteral) else arg.name


def validate(v, node, scope):
    # Physical names can come from an external LVS database, unlike MAP REQUIRED.
    for arg in node.arguments:
        if isinstance(arg, ast.PercGroup):
            arg, = arg.items
        if isinstance(arg, (ast.StringLiteral, ast.TraceName, ast.LayerRef)) and not _text(arg):
            v.error("semantic.directive.invalid_value", "Expected a nonempty name in PEX MAP", arg)


def finish(v, statements):
    mappings = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        args = node.arguments
        i = int(isinstance(args[0], ast.GeometryOption))
        model = ascii_name_key(_text(args[i]))
        i += 1
        while model and i < len(args):
            layer = args[i]
            i += 1
            marker = None
            if i < len(args) and isinstance(args[i], ast.PercGroup):
                selector, = args[i].items
                i += 1
                # PHOTONIC changes extraction, not the identity of a physical layer.
                if isinstance(selector, ast.NumberLiteral):
                    marker = selector.value
                elif not isinstance(selector, ast.GeometryOption):
                    marker = ascii_name_key(_text(selector))
            if not _text(layer) or marker == "":
                continue
            owners = mappings.setdefault((ascii_name_key(_text(layer)), marker), set())
            if any(other != model and compatible(owner, region) for other, owner in owners):
                v.error("semantic.pex.map_conflict", "Physical layer maps to different calibrated names", layer)
            owners.add((model, region))
