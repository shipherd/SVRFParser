"""Literal input selectors and output numbers of a LAYER MAP specification."""

from . import ast
from .exceptions import ParseError
from .measurement_fields import check_interval, check_measurement_bounds, head
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType as T

_CMP = PARSER_SPEC.table("comparison_symbols")
_KINDS = {"DATATYPE", "TEXTTYPE"}


def _independent(p, i, *, wrapped=False, target=False, optional=False):
    t = p.tokens[i]
    j = p._next_non_newline_index(i+1)
    after = p.tokens[j]
    if (after.raw in {"=", "{", ":", "::"} or
            after.offset == t.end_offset and after.type == T.IDENT) and p._field_definition(i):
        return True
    return (wrapped and (p._segmenter.starts_infix_line(i) or
            target and j == i+1 and (after.raw in {"?", "/", "*", "<", ">", "<=", ">=", "==", "!="}
                                      or optional and after.raw in {"+", "-", "%", "^", "&&", "||"})))


def _missing(p, label, i, *, independent_number=False):
    t = p.tokens[i]
    if independent_number or (t.type == T.IDENT and p._field_starts_statement(i)):
        raise ParseError(label, t.line, t.col, t, recovery_end=i, recovery_limit=i)
    p._field_error(label, i)


def _number(p, label, *, real=False, optional=False, target=False):
    i = p._next_non_newline_index()
    signed = p.tokens[i].raw in {"+", "-"}
    j = p._next_non_newline_index(i+1) if signed else i
    t = p.tokens[j]
    # A sign on the same line does not make the digits a new statement.
    wrapped = j != (i+1 if signed else p.pos)
    if t.type != T.NUMBER or _independent(p, j, wrapped=wrapped, target=target, optional=optional):
        if optional and not signed:
            return None
        _missing(p, label, j, independent_number=t.type == T.NUMBER)
    if not real and not isinstance(t.value, int):
        p._field_error(label, j)
    p.pos = j+1
    value = -t.value if signed and p.tokens[i].raw == "-" else t.value
    return value, i


def _selector(p):
    i = p._next_non_newline_index()
    if p.tokens[i].raw not in _CMP:
        value, start = _number(p, "Expected a non-negative LAYER MAP source number")
        if value < 0:
            p._field_error("Expected a non-negative LAYER MAP source number", start)
        return value
    bounds = []
    while p.tokens[i].raw in _CMP:
        p.pos = i+1
        value, start = _number(p, "Expected a numeric LAYER MAP constraint", real=True)
        number = p._finish_node(ast.NumberLiteral(value), start)
        bounds.append(p._finish_node(ast.Constraint(p.tokens[i].value, number), i))
        i = p._next_non_newline_index()
    return bounds


def _simple_map(p, start, i):
    # A complete row of plain integers is common in machine-generated layer tables.
    # Fall back before consuming anything if a newline or a following rule is ambiguous.
    tokens = p.tokens
    if i+4 >= p.length:
        return None
    a, kind, b, target = tokens[i+1:i+5]
    if not (kind.type == T.IDENT and kind.value in _KINDS and a.type == b.type == target.type == T.NUMBER
            and type(a.value) is type(b.value) is type(target.value) is int and 0 <= target.value <= 1048575):
        return None
    end, text = i+5, None
    if kind.value == "TEXTTYPE" and tokens[end].type == T.NUMBER:
        text = tokens[end].value
        if type(text) is not int or not 0 <= text <= 65535:
            return None
        end += 1
    if tokens[end].type == T.NEWLINE:
        nxt = tokens[p._next_non_newline_index(end)]
        if nxt.raw in {"{", "=", ":", "::"} or (kind.value == "TEXTTYPE" and text is None and
                (nxt.type == T.NUMBER or nxt.raw in {"+", "-"})):
            return None
    elif tokens[end].type != T.EOF:
        return None
    p.pos = end
    return ast.LayerMap(a.value, kind.value, b.value, target.value, text, **p._loc(start))


def parse(p, start, map_index):
    simple = _simple_map(p, start, map_index)
    if simple is not None:
        return simple
    p.pos = map_index+1
    node = ast.LayerMap(gds_num=_selector(p), **p._loc(start))
    i = p._next_non_newline_index()
    if not head(p, i, _KINDS):
        _missing(p, "Expected DATATYPE or TEXTTYPE", i)
    node.map_type = p.tokens[i].value
    p.pos = i+1
    node.type_num = _selector(p)
    for field, maximum in (("internal_num", 1048575), ("target_texttype", 65535)):
        optional = field == "target_texttype"
        if optional and node.map_type != "TEXTTYPE":
            break
        item = _number(p, "Expected an integer LAYER MAP target", optional=optional, target=True)
        if item is None:
            break
        value, i = item
        setattr(node, field, value)
        if not 0 <= value <= maximum:
            if node._invalid_targets is None:
                node._invalid_targets = {}
            node._invalid_targets[field] = p._finish_node(ast.NumberLiteral(value), i)
    t = p.tokens[p.pos]
    if t.raw in {"+", "-"} or t.type == T.NUMBER and not _independent(p, p.pos):
        p._field_error("Unexpected extra LAYER MAP target", p.pos)
    return node


def validate(v, node):
    for selector in (node.gds_num, node.type_num):
        if isinstance(selector, list):
            message = "LAYER MAP bounds must be nonnegative and cannot be < 0"
            if all(type(c.value.value) is int for c in selector):
                values = [c.value.value for c in selector]
                for c, x in zip(selector, values):
                    if x < 0 or x == 0 and c.op == "<":
                        v.error("semantic.layer_map.bound", message, c)
                check_interval(v, selector, "semantic.layer_map.interval", values=values[:2])
            else:
                check_measurement_bounds(v, selector, None, "semantic.layer_map.bound", message, "semantic.layer_map.interval")
    for name, value, maximum in (("internal_num", node.internal_num, 1048575),
                                 ("target_texttype", node.target_texttype, 65535)):
        if value is not None and not 0 <= value <= maximum:
            site = (node._invalid_targets or {}).get(name, node)
            v.error("semantic.layer_map.target_range", f"LAYER MAP target must be between 0 and {maximum}", site)
