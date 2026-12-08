"""Sizing with a per-polygon property, a different grammar from ordinary SIZE."""

from . import ast
from .measurement_fields import argument, head, keep_infix_line, no_extra_field, phrase, resume_before_field
from .name_syntax import name_from_span, spelled_name
from .offgrid import layer_lookup
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

OP = "DFM SIZE"
_MODES = {"OVERLAP", "INSIDE", "OUTSIDE", "UNDEROVER", "OVERUNDER"}
_KEYS = _MODES | {"BY", "STEP", "BEVEL", "ALLOW", "TRUNCATE"}
_MERGE = {"MIN", "MAX", "AVG"}
_MASK = {"INSIDE OF", "OUTSIDE OF"}


def _value(p, key):
    resume_before_field(p, 1, _KEYS)
    i = p._next_non_newline_index()
    named = key in {"BY", "STEP"}
    value = argument(p, _KEYS, OP+" "+key, "a size or property" if named else "a numeric value",
                     numeric=not named, keep_next=True)
    if named and isinstance(value, (ast.LayerRef, ast.StringLiteral)):
        first, end = i, p._segmenter.previous_non_newline_index(p.pos-1)+1
        while p.tokens[first].raw == "(" and p.tokens[end-1].raw == ")":
            first = p._next_non_newline_index(first+1)
            end = p._segmenter.previous_non_newline_index(end-2)+1
        name = name_from_span(p.tokens, first, end, preserve_case=True)
        return p._finish_node(ast.DfmSizeName(spelled_name(p.tokens, first, end, name)), i)
    return value


def parse(p, loc):
    resume_before_field(p, 1, {"BY"})
    layer = argument(p, _KEYS, OP, "an input layer", layer=True, keep_next=True)
    mods, seen = [], set()
    while True:
        i = p._next_non_newline_index()
        missing = None if "BY" in seen else "BY"
        if keep_infix_line(p, i, OP, missing):
            break
        key = p.tokens[i].value
        if missing and not head(p, i, {"BY"}):
            p._field_error(OP+" requires BY", i)
        if not head(p, i, _KEYS) or key == "BY" and not missing:
            break
        if key in {"INSIDE", "OUTSIDE"} and not head(p, p._next_non_newline_index(i+1), {"OF"}):
            break  # Leave an enclosing infix operation alone.
        slot = "mode" if key in _MODES else key
        if slot in seen:
            p._field_error(OP+" repeats "+slot, i)
        seen.add(slot)
        p.pos, args = i+1, []
        if key in {"BY", "STEP", "TRUNCATE", "BEVEL"}:
            args.append(_value(p, key))
            if key == "BEVEL" and head(p, j := p._next_non_newline_index(), {"ALLOW"}):
                n = p._next_non_newline_index(j+1)
                if p.tokens[n].type != T.NUMBER or p.tokens[n].raw != "45":
                    p._field_error("DFM SIZE BEVEL requires ALLOW 45", j)
                p.pos = n+1
                args.append(p._finish_node(ast.GeometryOption("ALLOW 45", []), j))
        elif key == "ALLOW":
            p._field_error("ALLOW 45 requires DFM SIZE BEVEL", i)
        elif key in {"INSIDE", "OUTSIDE"}:
            phrase(p, ("OF",), key)
            key += " OF"
            args.append(argument(p, _KEYS, key, "a bounding layer", layer=True, keep_next=True))
        elif key == "OVERLAP":
            phrase(p, ("ONLY",), key)
            key = "OVERLAP ONLY"
        elif key == "OVERUNDER" and head(p, j := p._next_non_newline_index(), _MERGE):
            p.pos = j+1
            args.append(p._finish_node(ast.GeometryOption(p.tokens[j].value, []), j))
        mods.append(p._finish_node(ast.GeometryOption(key, args), i))
    return ast.DRCOp(OP, [layer], [], mods, **loc)


def check_tail(p):
    # An enclosing operation can own the next operand or BY field.
    if head(p, p.pos, {"BY"}):
        p._field_error(OP+" repeats BY", p.pos)
    if head(p, p.pos, _MERGE) and not p._field_starts_statement(p.pos):
        p._field_error("MIN, MAX or AVG requires OVERUNDER", p.pos)
    no_extra_field(p, OP)


def fact_fields(op):
    for layer in op.operands:
        yield "layer", layer
    for f in op.modifiers:
        if f.arguments and not isinstance(f.arguments[0], (ast.DfmSizeName, ast.GeometryOption)):
            yield ("layer" if f.kind in _MASK else "scalar"), f.arguments[0]


def validate(v, op, scope):
    number = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    kind = layer_lookup(v, scope)
    def polygon(layer):
        if kind(layer) in {"edge", "error"}:
            v.error("semantic.dfm_size.layer_kind", "DFM SIZE requires a polygon layer", layer)
    polygon(op.operands[0])
    by = distance = bevel = mode = None
    numeric_step = True
    for f in op.modifiers:
        key = f.kind
        if key in _MASK:
            polygon(f.arguments[0])
        elif key in {"UNDEROVER", "OVERUNDER", "OVERLAP ONLY"}:
            mode = key
        else:
            x = f.arguments[0]
            value = None if isinstance(x, ast.DfmSizeName) else constant_number(x, lookup=number, on_error=v.error)
            if key == "BY":
                by, distance = x, value
            elif key == "STEP":
                numeric_step = value is not None
                if numeric_step and value < 0:
                    v.error("semantic.dfm_size.step", "DFM SIZE STEP must be nonnegative", x)
            elif key == "BEVEL":
                bevel = f
                if value is not None and (value <= 0 or not value.is_integer()):
                    v.error("semantic.dfm_size.bevel", "DFM SIZE BEVEL must be a positive integer", x)
            elif key == "TRUNCATE" and value is not None and value < 0:
                v.error("semantic.dfm_size.truncate", "DFM SIZE TRUNCATE must be nonnegative", x)
    if distance is not None:
        if numeric_step:
            v.error("semantic.dfm_size.property", "DFM SIZE requires a property for BY or STEP", by)
        if distance < 0 and mode in {"UNDEROVER", "OVERUNDER"}:
            v.error("semantic.dfm_size.distance", "This DFM SIZE mode requires a nonnegative BY value", by)
    if bevel and mode:
        v.error("semantic.dfm_size.bevel_conflict", "DFM SIZE BEVEL conflicts with the selected mode", bevel)
