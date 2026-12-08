"""Ordered directional clauses for GROW and SHRINK, in any primary position."""

from . import ast
from .measurement_fields import argument, atom_end, head, keep_infix_line, resume_before_field, scalar_end
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

OPS = {"GROW", "SHRINK"}
DIRECTIONS = {"BOTTOM", "LEFT", "RIGHT", "TOP"}
FIELDS = DIRECTIONS | {"SEQUENTIAL"}
WORDS = FIELDS | OPS
_BY = {"BY"}
_RESERVED = OPS | _BY | {"SEQUENTIAL"}


def _direction(p, i):
    return head(p, i, DIRECTIONS) and head(p, p._next_non_newline_index(i+1), _BY)


def _reserved_scalar(p, i):
    return head(p, i, _RESERVED) or _direction(p, i)


def _field_end(p, i):
    if head(p, i, {"SEQUENTIAL"}):
        return i+1
    if _direction(p, i):
        by = p._next_non_newline_index(i+1)
        return scalar_end(p, p._next_non_newline_index(by+1), _reserved_scalar)
    return None


def _complete_row(p, start):
    """Does the next physical row already contain its own input, primary and direction?"""
    t = p.tokens[start]
    if t.type not in {T.IDENT, T.NUMBER, T.STRING} and t.raw not in {"(", "$"}:
        return False
    if p.tokens[start+1].raw in {"=", "{"}:
        return False
    i, op, layer, direction, sequential = start, None, False, False, False
    while True:
        t = p.tokens[i]
        if t.type in {T.NEWLINE, T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"}", ")"}:
            return bool(op and layer and direction and (not sequential or op == "GROW"))
        if head(p, i, OPS) and not op:
            op, end = t.value, i+1
        elif head(p, i, {"SEQUENTIAL"}) and not sequential:
            sequential, end = True, i+1
        elif _direction(p, i):
            direction, end = True, _field_end(p, i)
        elif not layer and not head(p, i, _RESERVED) and not p._field_definition(i):
            layer, end = True, atom_end(p, i)
        else:
            return False
        if end is None or p.tokens[end-1].line != p.tokens[start].line:
            return False
        i = end


def _tail_has_input(p, primary):
    end = primary+1
    while True:
        i = p._next_non_newline_index(end)
        if i != end and _complete_row(p, i):
            return False
        after = _field_end(p, i)
        if after is None:
            break
        end = after
    t = p.tokens[i]
    return (t.type in {T.IDENT, T.NUMBER, T.STRING} or t.raw in {"(", "$"}) and not (
        head(p, i, OPS) or p._field_definition(i) or t.type == T.IDENT and
        p.tokens[i+1].raw not in {":", "::"} and t.value in p._segmenter.config.infix_words or
        i != end and (p._field_starts_statement(i) or p._segmenter.starts_infix_line(i)))


def primary_at(p, start, *, left=False):
    if not head(p, start, OPS) and _field_end(p, start) is None:
        return None
    i, have_layer = start, left
    while not head(p, i, OPS):
        end = _field_end(p, i)
        if end is None:
            if have_layer or head(p, i, _RESERVED) or _direction(p, i) or p._field_definition(i):
                return None
            end = atom_end(p, i)
            if end is None:
                return None
            have_layer = True
        i = p._next_non_newline_index(end)
    return None if have_layer and _tail_has_input(p, i) else i


def _later_direction(p, primary):
    i = p._next_non_newline_index(primary+1)
    have_input = False
    while True:
        if _direction(p, i):
            return True
        if head(p, i, {"SEQUENTIAL"}):
            end = i+1
        elif not have_input and not head(p, i, _RESERVED) and not p._field_definition(i):
            end = atom_end(p, i)
            if end is None:
                return False
            have_input = True
        else:
            return False
        i = p._next_non_newline_index(end)


def _following_owner(p, start):
    # Both operations can have options before their primary. Prefer an intact
    # prefix on its own line; otherwise reserve a direction the next one needs.
    i, row, last_direction, sequential = start, None, None, None
    layer = False
    while not head(p, i, OPS):
        if i and p.tokens[i-1].type == T.NEWLINE and _complete_row(p, i):
            return (i, i+1) if i == start else (None, i)
        end = _field_end(p, i)
        if end is not None:
            if i and p.tokens[i-1].type == T.NEWLINE:
                row = i
            if head(p, i, {"SEQUENTIAL"}):
                sequential = i
            else:
                last_direction = i
        elif not layer and not head(p, i, _RESERVED) and not _direction(p, i) and not p._field_definition(i):
            end = atom_end(p, i)
            if end is None:
                return None, i+1
            layer = True
        else:
            return None, i+1
        i = p._next_non_newline_index(end)
    if layer and _tail_has_input(p, i):
        return None, i+1
    cut = None
    if row is not None and p.tokens[row].line == p.tokens[i].line:
        cut = row
    elif last_direction is not None and not _later_direction(p, i):
        cut = row if row is not None and row <= last_direction else start
    if cut is not None and sequential is not None and cut <= sequential and p.tokens[i].value == "SHRINK":
        return None, sequential+1
    return cut, i+1


def parse(p, primary, left=None):
    token = p.tokens[primary]
    op = token.value
    fields = []
    have_direction = sequential = False
    cut, checked = None, 0
    while True:
        i = p._next_non_newline_index()
        if i == primary:
            p.pos = i+1
            continue
        direction = _direction(p, i)
        missing = "an input layer" if left is None else None if have_direction else "a directional BY clause"
        if i > primary and not missing and (direction or head(p, i, {"SEQUENTIAL"})):
            if i >= checked:
                cut, checked = _following_owner(p, i)
            if i == cut:
                break
        if i > primary and not direction and keep_infix_line(p, i, op, missing):
            break
        if direction:
            by = p._next_non_newline_index(i+1)
            p.pos = by+1
            value = p._next_non_newline_index()
            if _direction(p, value):
                p._field_error(op + " requires a distance", value)
            amount = argument(p, _RESERVED, op, "a distance", bp=35, keep_next=True)
            fields.extend((p.tokens[i].value, ("BY", amount)))
            have_direction = True
        elif head(p, i, {"SEQUENTIAL"}):
            if op != "GROW" or sequential:
                p._field_error("SEQUENTIAL is allowed once on GROW only", i)
            sequential = True
            p.pos = i+1
            fields.append("SEQUENTIAL")
        elif head(p, i, _BY):
            p._field_error(op + " requires a direction before BY", i)
        elif left is None:
            resume_before_field(p, 1, WORDS)
            left = argument(p, _RESERVED, op, "an input layer", layer=True, bp=35, keep_next=True)
        elif missing:
            p._field_error(op + " requires " + missing, i)
        elif head(p, i, DIRECTIONS) and i == p.pos:
            p._field_error(op + " direction requires BY", i)
        else:
            break
    return ast.DRCOp(op, [left], [], fields, **p._loc(token))


def fact_fields(node):
    for layer in node.operands:
        if isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
            yield "layer", layer
    for field in node.modifiers:
        if isinstance(field, tuple) and field[0] == "BY":
            yield "scalar", field[1]


def validate(v, node, scope):
    sequential = node.op == "GROW" and "SEQUENTIAL" in node.modifiers
    if node.operands:
        layer = node.operands[0]
        kind = layer_lookup(v, scope)(layer)
        if kind == "error" or kind == "edge" and sequential:
            v.error("semantic.directional_size.layer_kind",
                    "SEQUENTIAL requires a polygon layer" if sequential else
                    "Directional sizing requires a polygon or derived edge layer", layer)
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for field in node.modifiers:
        if isinstance(field, tuple) and field[0] == "BY":
            value = constant_number(field[1], lookup=lookup, on_error=v.error, quoted_refs=True)
            if not sequential and value is not None and value < 0:
                v.error("semantic.directional_size.distance",
                        "Directional distance must be nonnegative without GROW SEQUENTIAL", field[1])
