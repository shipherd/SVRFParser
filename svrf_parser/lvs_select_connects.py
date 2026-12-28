"""LVS connectivity selection by layer pattern or explicit connections."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, name_from_span, spelled_name
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("LVS", mode, "SELECT", "CONNECTS") for mode in ("RECON", "SI")}
_KEYS = {"ALL", "BY"}


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
        return True
    if t.raw == "(":
        return p._segmenter.starts_infix_line(i)
    if t.type not in NAME_PART_TYPES:
        return False
    if directive_scalars.boundary(p, i, field=True):
        return True
    return (t.type == T.IDENT and p.tokens[i + 1].raw not in {":", "::"}
            and t.value in p._segmenter.config.infix_words)


def _layer_keyword(p, i):
    if not head(p, i, {"LAYER"}):
        return False
    # A dangling BY must not claim a declaration, even when its fields wrap.
    j = p._next_non_newline_index(i + 1)
    if p.tokens[j].type not in {T.IDENT, T.STRING}:
        return True
    end = atom_end(p, j)
    if end is None:
        return True
    k = p._next_non_newline_index(end)
    if head(p, j, {"RESOLUTION"}) and p.tokens[k].type in {T.IDENT, T.STRING}:
        return False
    if head(p, j, {"MAP"}) and p.tokens[k].raw in p._segmenter.config.comparison_symbols:
        return False
    return p.tokens[k].type != T.NUMBER or _boundary(p, j) or _boundary(p, k)


def _issue(p, i, message, opening=None):
    # A closed list owns its contents, even if they resemble an assignment.
    # For an unfinished list, stop at the next independent statement instead.
    close = p._segmenter.closing_bracket(opening) if opening is not None else None
    end = i if close is None else p._next_non_newline_index(close + 1)
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            close = p._segmenter.closing_bracket(end)
            if close is not None:
                end = close
        elif head(p, end, {"BY"}):
            j = p._next_non_newline_index(end + 1)
            if _layer_keyword(p, j):
                end = j
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _layer(p, i, opening=None):
    t = p.tokens[i]
    end = i + 1
    # Detect a dangling qualifier before definition lookahead crosses a newline.
    while t.type in {T.IDENT, T.STRING} and p.tokens[end].raw in {":", "::"}:
        if p.tokens[end + 1].type not in NAME_PART_TYPES:
            _issue(p, end, "Expected a qualified layer name", opening)
        end += 2
    stop = _boundary(p, i)
    if stop and opening is None:
        return None
    if stop or t.type not in {T.IDENT, T.STRING} or head(p, i, _KEYS):
        _issue(p, i, "Expected a layer name", opening)
    for j in range(i, end, 2):
        part = p.tokens[j]
        if part.type == T.STRING:
            if not closed_string(part.raw):
                _issue(p, j, "Unterminated quoted layer name", opening)
            if opening is not None and "*" in part.value:
                _issue(p, j, "Layer patterns require BY LAYER", opening)
    p.pos = end
    if end == i + 1:
        layer = ast.StringLiteral(t.value) if t.type == T.STRING else ast.LayerRef(t.raw.upper())
    else:
        name = name_from_span(p.tokens, i, end)
        layer = ast.LayerRef(spelled_name(p.tokens, i, end, name))
    return p._finish_node(layer, i)


def _connection(p, opening):
    p.pos = opening + 1
    items = [_layer(p, p._next_non_newline_index(), opening) for _ in range(2)]
    i = p._next_non_newline_index()
    if head(p, i, {"BY"}):
        p.pos = i + 1
        contact = _layer(p, p._next_non_newline_index(), opening)
        items.append(p._finish_node(ast.GeometryOption("BY", [contact]), i))
        i = p._next_non_newline_index()
    if p.tokens[i].raw != "]":
        _issue(p, i, "Expected ']' after connection layers", opening)
    p.pos = i + 1
    return p._finish_node(ast.BracketExpr(items), opening)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    first = p._next_non_newline_index()
    if not head(p, first, _KEYS) or (
            next_field_infix(p, first) and directive_scalars.boundary(p, first, field=True)):
        _issue(p, first, "Expected ALL or BY in " + " ".join(words))
    kind = p.tokens[first].value
    p.pos = first + 1
    values = []
    i = p._next_non_newline_index()
    if kind == "BY":
        if _layer_keyword(p, i):
            kind = "BY LAYER"
            p.pos = i + 1
            i = p._next_non_newline_index()
            while (layer := _layer(p, i)) is not None:
                values.append(layer)
                i = p._next_non_newline_index()
            if not values:
                _issue(p, i, "Expected a layer name after BY LAYER")
        else:
            while p.tokens[i].raw == "[":
                values.append(_connection(p, i))
                i = p._next_non_newline_index()
            if not values:
                _issue(p, i, "Expected a bracketed connection after BY")
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field in " + " ".join(words))
    option = p._finish_node(ast.GeometryOption(kind, values), first)
    return ast.Directive(words, [option], **p._loc(start))


def fields(node):
    for item in node.arguments[0].walk():
        if isinstance(item, (ast.LayerRef, ast.StringLiteral)):
            name = item.name if isinstance(item, ast.LayerRef) else item.value
            yield ("literal" if "*" in name else "layer"), item


def validate(v, node, scope):
    for role, layer in fields(node):
        name = layer.name if isinstance(layer, ast.LayerRef) else layer.value
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty layer name", layer)
        elif role == "layer":
            v._warn_unknown_layer("semantic.reference.undefined", name, layer, scope, named=True)
