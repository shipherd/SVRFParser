"""Hierarchical layout base cells and original base layers."""

from . import ast
from .exceptions import ParseError
from .lvs_netlist_property import _postfix_measure
from .measurement_fields import atom_end, head, next_field_infix, reject_bracket_field
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .pex_net_selectors import _name_end
from .pex_slots import _prefix_operation
from .rule_groups import closed_string
from .semantic_original_layers import require_original
from .tokens import TokenType as T


CELL = ("LAYOUT", "BASE", "CELL")
LAYER = ("LAYOUT", "BASE", "LAYER")
HEADS = {CELL, LAYER}


def _boundary(p, i, end):
    t = p.tokens[i]
    if t.raw == "(":
        op = atom_end(p, i)
        return op is not None and (_postfix_measure(p, op)
                                   or head(p, op, p._segmenter.config.infix_words | {"NOT"}))
    if t.type not in NAME_PART_TYPES:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
    if p._field_definition(i) or _postfix_measure(p, end):
        return True
    if (end == i+1 and t.type == T.IDENT
            and (p._field_starts_statement(i) or t.value in p._segmenter.config.infix_words)):
        return True
    if not next_field_infix(p, i):
        return False
    # A complete prefix operation owns its two inputs, not the last list item.
    left = p._next_non_newline_index(end+1)
    return p._field_starts_statement(left) or not _prefix_operation(p, end)


def _issue(p, i, message):
    # Resume at a whole statement, including the input of a postfix measure.
    stop = i
    while p.tokens[stop].type != T.NEWLINE:
        t = p.tokens[stop]
        end = _name_end(p, stop, wrap=True) if t.type in NAME_PART_TYPES else stop+1
        if _boundary(p, stop, end):
            break
        if t.raw == "(":
            end = atom_end(p, stop) or end
        elif t.raw == "[":
            end = (p._segmenter.closing_bracket(stop) or stop) + 1
        stop = end
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=stop, recovery_limit=stop)


def _field_end(p, i, cells):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        # Check dangling separators before definition lookahead can join rows.
        end = _name_end(p, i, wrap=True)
        if p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Incomplete qualified name")
    elif cells and t.raw == "$":
        end = i+1
    else:
        return i+1
    if not cells or p.tokens[end-1].type == T.STRING:
        return end
    end = p._compact_field_end(end-1)
    if t.raw == "$":
        # Own the closing brace of an empty variable, not the enclosing block.
        if (end == i+1 or p.tokens[i+1].raw == "{" and
                (p.tokens[i+2].raw == "}" or not any(k.raw == "}" for k in p.tokens[i+2:end]))):
            raise ParseError("Incomplete base cell variable", t.line, t.col, t,
                             recovery_end=end, recovery_limit=end)
    if p.tokens[end-1].raw in {":", "::"}:
        _issue(p, end-1, "Incomplete base cell name")
    return end


def parse(p, words, end):
    start = p._cur()
    # CELL or LAYER can instead begin a qualified assignment or rule check.
    if p._field_definition(end-1):
        p.pos = end-1
        return ast.Directive(words[:-1], [], **p._loc(start))
    cells = tuple(words) == CELL
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        end = _field_end(p, i, cells)
        if _boundary(p, i, end):
            break
        if t.raw == "[":
            p.pos = i
            reject_bracket_field(p, "A base name")
        if cells:
            if t.type not in NAME_PART_TYPES and t.raw != "$":
                _issue(p, i, "Expected a base cell name")
        elif t.type not in {T.IDENT, T.STRING}:
            _issue(p, i, "Expected an original layer name")
        for j in range(i, end):
            part = p.tokens[j]
            if part.type == T.STRING and not closed_string(part.raw):
                _issue(p, j, "Unterminated name")
            if part.raw in {"*", "?"} or part.type == T.IDENT and "?" in part.raw:
                _issue(p, j, "Quote wildcard names")
        p.pos = end
        if t.type == T.STRING and end == i+1:
            value = ast.StringLiteral(t.value)
        elif cells:
            value = ast.TraceName("".join(k.raw for k in p.tokens[i:end] if k.type != T.NEWLINE))
        else:
            name = name_from_span(p.tokens, i, end)
            value = ast.LayerRef(name if end == i+1 else spelled_name(p.tokens, i, end, name))
        args.append(p._finish_node(value, i))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    role = "layer" if tuple(node.keywords) == LAYER else "literal"
    for arg in node.arguments:
        yield role, arg


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a name in " + " ".join(node.keywords), node)
    for role, arg in fields(node):
        name = arg.value if isinstance(arg, ast.StringLiteral) else arg.name
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", arg)
        elif role == "layer":
            # Unlike fill or optical layers, even quoted names are exact references.
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
            require_original(v, arg, scope, "semantic.layout_base.original_layer",
                             "LAYOUT BASE LAYER requires an original input layer")
