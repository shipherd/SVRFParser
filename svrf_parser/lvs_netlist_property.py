"""Device selectors and literal properties for the extracted netlist."""

from . import ast, lvs_spice_cells
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .tokens import TokenType as T


HEADS = {("LVS", "NETLIST", "PROPERTY")}
_MEASURES = {"AREA", "LENGTH", "PERIMETER"}


def _name_end(p, i):
    # Leave a dangling qualifier on this statement, not on the next definition.
    while p.tokens[sep := p._next_non_newline_index(i + 1)].raw in {":", "::"}:
        i = p._next_non_newline_index(sep + 1)
        if (p.tokens[i].type not in NAME_PART_TYPES
                or i != sep + 1 and (p._field_starts_statement(i) or next_field_infix(p, i))):
            return sep
    return i + 1


def _postfix_measure(p, i):
    return (head(p, i, _MEASURES)
            and p.tokens[p._next_non_newline_index(i + 1)].raw in p._segmenter.config.comparison_symbols)


def _boundary(p, i, *, first_property=False):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and (head(p, end, p._segmenter.config.infix_words) or _postfix_measure(p, end))
    if t.type not in NAME_PART_TYPES:
        return False
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        return False
    if p._field_definition(i) or _postfix_measure(p, end):
        return True
    if next_field_infix(p, i):
        op = end
        if p.tokens[end].value == "NOT":
            op = p._next_non_newline_index(end + 1)
            if head(p, op, _MEASURES):
                return _postfix_measure(p, op)
        # A complete prefix Boolean can follow the required property. Once
        # that property exists, preserve the existing multi-input infix parse.
        if not (first_property and t.type != T.NUMBER
                and head(p, op, p._segmenter.config.prefix_boolean_ops)
                and lvs_spice_cells._prefix_operation(p, op)):
            return True
    if t.type != T.IDENT or end != i + 1:
        return False
    # A measurement spelling can name a property. A selection needs a bound.
    if t.value in _MEASURES:
        j = p._next_non_newline_index(i + 1)
        end = atom_end(p, j)
        bound = j if end is None else p._next_non_newline_index(end)
        return p.tokens[bound].raw in p._segmenter.config.comparison_symbols
    return p._field_starts_statement(i)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i, label, *, enclosed=False):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES:
        _issue(p, i, "Expected " + label)
    end = _name_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Expected a qualified name")
    if end == i + 1 and t.type == T.NUMBER:
        _issue(p, i, "Expected " + label)
    if enclosed and p.tokens[p._next_non_newline_index(end)].raw != ")" and _boundary(p, i):
        _issue(p, i, "Expected " + label)
    p.pos = end
    if end == i + 1 and t.type == T.STRING:
        return p._finish_node(ast.StringLiteral(t.value), i)
    raw = "".join(part.raw for part in p.tokens[i:end] if part.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(raw), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        component = _name(p, i, "a device component type")
        model = None
        opening = p._next_non_newline_index()
        if p.tokens[opening].raw == "(" and not _boundary(p, opening):
            p.pos = opening + 1
            model = _name(p, p._next_non_newline_index(), "a component subtype", enclosed=True)
            if not p._take_field_token(T.SYMBOL, ")"):
                _issue(p, p._next_non_newline_index(), "Expected ')' after a component subtype")
        args.append(p._finish_node(ast.DeviceSelector(component, model), i))
        while not _boundary(p, i := p._next_non_newline_index(), first_property=len(args) == 1):
            args.append(_name(p, i, "a device property name"))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        yield "literal", field


def validate(v, node, scope):
    if len(node.arguments) < 2:
        v.error("semantic.directive.missing_argument", "Expected a device and at least one property", node)
        return
    selector, *properties = node.arguments
    for name in (selector.component_type, selector.component_subtype, *properties):
        if isinstance(name, ast.StringLiteral) and not name.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty device or property name", name)
