"""Single-device filters for PEX netlist output."""

from . import ast, rectangles
from .command_dictionary import match_selector_command, match_tokens
from .drc_print import _postfix
from .exceptions import ParseError
from .layout_input_layers import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .rule_groups import closed_string
from .tokens import TokenType as T


HEADS = {("PEX", "NETLIST", "FILTER")}
_SIDES = {"LAYOUT", "SOURCE"}


def _prefix(p, op):
    if p.tokens[op].value == "NOT":
        kind, words, end = p._segmenter.expression_head(op)
        if words == ("NOT", "RECTANGLE"):
            return not rectangles.postfix(p, end)
        if kind in {"selection", "width", "neighbor"} or words == ("NOT", "ANGLE"):
            return p.tokens[p._next_non_newline_index(end)].raw not in p._segmenter.config.comparison_symbols
    return _prefix_operation(p, op)


def _key(p, i, *, side_slot=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
            or p._field_definition(i)):
        return None
    end = atom_end(p, i)
    if end is not None:
        if _postfix(p, end) or head(p, end, {"RECTANGLE"}) and rectangles.postfix(p, end+1):
            return None
        # A complete prefix operation needs no input from the filter.
        grouped = t.raw == "(" and head(p, end, p._segmenter.config.infix_words)
        if (grouped or next_field_infix(p, i)) and not _prefix(p, end):
            return None
    if t.type == T.IDENT and end == i + 1:
        if t.value in _SIDES:
            # LAYOUT can precede TEXT DEPTH, but LAYOUT PATH starts a new command.
            command = match_selector_command if side_slot else match_tokens
            return None if command(p.tokens, i) else t.value
        if t.value == "SHORT":
            return t.value
        if p._field_starts_statement(i):
            return None
    return ""


def _issue(p, i, message, opening=None):
    # A definition inside a rejected, balanced subtype is not a new statement.
    after = atom_end(p, opening) if opening is not None else None
    end = p._next_non_newline_index(after) if after is not None else i
    while _key(p, end) is not None:
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            end = (atom_end(p, end) or end + 1) - 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _name_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _selector_name(p, i, *, opening=None):
    model = opening is not None
    t = p.tokens[i]
    end = atom_end(p, i) if t.type in NAME_PART_TYPES else None
    if t.type in NAME_PART_TYPES and end is None:
        _issue(p, i, "Expected a qualified name", opening)
    key = _key(p, i)
    following = p._next_non_newline_index(end) if end is not None else i
    enclosed = end is not None and p.tokens[following].raw == ")"
    # A dangling qualifier cannot make the next statement part of this name.
    if end is not None and not enclosed:
        for j in range(i + 1, end):
            sep = p.tokens[j]
            if sep.raw not in {":", "::"}:
                continue
            part = p._next_non_newline_index(j+1)
            attached = p.tokens[j-1].end_offset == sep.offset and sep.end_offset != p.tokens[part].offset
            if (part == j+1 and not attached) or _key(p, part) is not None:
                continue
            # Keep a spaced keyword in an otherwise complete qualified type,
            # unless it begins a longer command such as LAYOUT PATH.
            if (part == j+1 and not model and key is not None
                    and (p.tokens[following].raw == "(" or _key(p, following, side_slot=True) != "")):
                hit = match_selector_command(p.tokens, part)
                if not hit or hit[1] <= end:
                    continue
            _issue(p, j, "Expected a qualified name", opening)
    if not model and key is None:
        return None
    if (end is None or end == i + 1 and t.type == T.NUMBER
            or key is None and not enclosed or key and not model):
        _issue(p, i, "Expected a component subtype" if model else "Expected a device component type", opening)
    for j in range(i, end):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated device name", opening)
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    raw = "".join(x.raw for x in p.tokens[i:end] if x.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(raw), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    component = _selector_name(p, i)
    if component is None:
        return ast.Directive(words, args, **p._loc(start))
    model = None
    j = p._next_non_newline_index()
    if p.tokens[j].raw == "(" and _key(p, j) is not None:
        p.pos = j + 1
        model = _selector_name(p, p._next_non_newline_index(), opening=j)
        if not p._take_field_token(T.SYMBOL, ")"):
            _issue(p, p._next_non_newline_index(), "Expected ')' after a component subtype", j)
    args.append(p._finish_node(ast.DeviceSelector(component, model), i))
    i = p._next_non_newline_index()
    key = _key(p, i, side_slot=True)
    for choices in (_SIDES, {"SHORT"}):
        if key in choices:
            p.pos = i + 1
            args.append(p._finish_node(ast.GeometryOption(key, []), i))
            i = p._next_non_newline_index()
            key = _key(p, i)
    if key is not None:
        _issue(p, i, "Unexpected field in PEX NETLIST FILTER")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    if not node.arguments:
        v.error("semantic.directive.missing_argument", "Expected a device component type", node)
        return
    selector = node.arguments[0]
    for name in (selector.component_type, selector.component_subtype):
        if isinstance(name, ast.StringLiteral) and not name.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty device name", name)
    component = selector.component_type
    text = component.value if isinstance(component, ast.StringLiteral) else component.name
    if "*" in text or "?" in text:
        v.error("semantic.directive.invalid_value", "Component types cannot contain wildcards", component)
