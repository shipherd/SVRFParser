"""Grammar shared by the positive and negative text-selection operations."""

from . import ast
from .command_dictionary import match_tokens
from .measurement_fields import argument, bounds, head, phrase
from .semantic_original_layers import require_original
from .symbol_availability import Availability
from .tokens import TokenType as T

OPS = {"WITH TEXT", "NOT WITH TEXT"}
HEADS = frozenset({"PRIMARY", "DEPTH", "CASE", "UNIQUE", "INSIDE"})
_TAIL = {"PRIMARY": ("ONLY",), "CASE": ("SENSITIVE",), "INSIDE": ("OF", "CELL")}
_ORDER = {"PRIMARY ONLY": 0, "DEPTH": 0, "CASE SENSITIVE": 1, "UNIQUE": 2, "INSIDE OF CELL": 3}


def _inside_cell(p, i):
    if not head(p, i, {"INSIDE"}):
        return False
    j = p._next_non_newline_index(i+1)
    return head(p, j, {"OF"}) and head(p, p._next_non_newline_index(j+1), {"CELL"})


def _next_infix(p, i):
    if not p._segmenter.starts_infix_line(i):
        return False
    end = p._segmenter.scan_name_end(i)
    return end is None or not _inside_cell(p, p._next_non_newline_index(end))


def _field(p, i):
    if not head(p, i, HEADS):
        return None
    key = p.tokens[i].value
    if key == "INSIDE" and not _inside_cell(p, i):
        return None  # Ordinary INSIDE and INSIDE CELL are separate operations.
    if i != p.pos and _next_infix(p, i):
        return None
    return key


def _continues_name(p, i):
    # A keyword alone on its line can be a required name. Do not take a
    # complete directive such as TEXT DEPTH PRIMARY on the following line.
    if p.tokens[i+1].type != T.NEWLINE:
        return False
    match = match_tokens(p.tokens, i)
    if match and " " in match[0].name:
        return False
    j = p._next_non_newline_index(i+1)
    if _complete_field(p,j):
        return True
    return (p.tokens[j].type in {T.IDENT, T.NUMBER, T.STRING} and not p._field_definition(j)
            and _complete_field(p, p._next_non_newline_index(j+1)))


def _complete_field(p,i):
    key = _field(p,i)
    if key in {"UNIQUE","INSIDE"}:
        return True
    j = p._next_non_newline_index(i+1) if key else i
    return (key in {"PRIMARY","CASE"} and head(p,j,{_TAIL[key][0]})
            or key == "DEPTH" and p.tokens[j].raw in {"<", "<=", "==", "!=", ">=", ">"})


def _name(p, cell, stop_tokens, stop_on_newline):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    key = _field(p, i)
    if key and not cell:
        j = p._next_non_newline_index(i+1)
        if (key == "INSIDE" or key in {"PRIMARY","CASE"} and head(p,j,{_TAIL[key][0]})
                or key == "DEPTH" and p.tokens[j].raw in {"<", "<=", "==", "!=", ">=", ">"}):
            return None
    if (p._field_definition(i) or i != p.pos and
            (_next_infix(p, i) or p._field_starts_statement(i) and not _continues_name(p, i))):
        return None
    if cell and (t.type in {T.IDENT, T.NUMBER} or t.raw == "*"):
        # Preserve bare wildcard spelling for validation instead of parsing multiplication.
        end = i + 1
        while (p.tokens[end].offset == p.tokens[end-1].end_offset and
               (p.tokens[end].type in {T.IDENT, T.NUMBER} or p.tokens[end].raw in {"*", ":", "::"})):
            end += 1
        p.pos = end
        return p._finish_node(ast.LayerRef("".join(part.raw for part in p.tokens[i:end])), i)
    if t.type not in {T.IDENT, T.NUMBER, T.STRING} and t.raw != "$" and not (not cell and t.raw == "?"):
        return None
    p.pos = i
    return p._parse_selection_name(stop_tokens, stop_on_newline) if cell else p._parse_text_filter(stop_tokens, stop_on_newline)


def parse(p, op, left, loc, stop_tokens, stop_on_newline):
    args, options = ([] if left is None else [left]), []
    if left is None:
        i = p._next_non_newline_index()
        if (not _field(p,i) and not p._field_definition(i) and p._can_start_expression_token(p.tokens[i])
                and (i == p.pos or not p._field_starts_statement(i))):
            p.pos = i
            args.append(p._parse_expression(50, stop_tokens, stop_on_newline, context="layer"))
    if args:
        name = _name(p, False, stop_tokens, stop_on_newline)
        if name is not None:
            args.append(name)
            i = p._next_non_newline_index()
            if i == p.pos or not _next_infix(p, i):
                layer = argument(p, HEADS, op, "a text layer", layer=True, optional=True)
                if (layer is None and p.tokens[i].type==T.IDENT and not head(p,i,HEADS) and not p._field_definition(i)
                        and _complete_field(p,p._next_non_newline_index(i+1)) and not match_tokens(p.tokens,i)):
                    p.pos = i
                    layer = argument(p, HEADS, op, "a text layer", layer=True)
                if layer is not None:
                    args.append(layer)
    while (key := _field(p, i := p._next_non_newline_index())):
        p.pos = i+1
        values = []
        if key in _TAIL:
            phrase(p, _TAIL[key], key)
            key += " " + " ".join(_TAIL[key])
        if key == "DEPTH":
            values = bounds(p, HEADS, key, numeric=True)
            if not values:
                p._field_error("DEPTH requires a constraint")
        elif key == "INSIDE OF CELL":
            value = _name(p, True, stop_tokens, stop_on_newline)
            if value is None:
                p._field_error("INSIDE OF CELL requires a cell name")
            values.append(value)
        options.append(p._finish_node(ast.GeometryOption(key, values), i))
    return ast.DRCOp(op, args, [], options, **loc)


def validate(v, op, scope):
    if len(op.operands) < 2:
        v.error("semantic.drc.with_text.missing_filter", op.op+" requires an input layer and text name", op)
    elif isinstance(op.operands[1], ast.NumberLiteral):
        v.error("semantic.text_filter.numeric_name", "Quote a numeric text name", op.operands[1])
    if len(op.operands)>2:
        require_original(v,op.operands[2],scope,"semantic.text_filter.text_layer","The text layer must be an original layer or layer set")
    seen, order = set(), -1
    for field in op.modifiers:
        if not isinstance(field, ast.GeometryOption) or field.kind not in _ORDER:
            continue
        key = field.kind
        if key == "DEPTH":
            v.text_depths.append((field, scope.branch_path))
        if key in seen:
            v.error("semantic.text_filter.duplicate", "Repeated text-selection option", field)
        elif key in {"PRIMARY ONLY", "DEPTH"} and seen & {"PRIMARY ONLY", "DEPTH"}:
            v.error("semantic.text_filter.hierarchy", "Choose PRIMARY ONLY or DEPTH", field)
        elif _ORDER[key] < order:
            v.error("semantic.text_filter.order", "Text-selection options are out of order", field)
        if key == "UNIQUE" and op.op == "NOT WITH TEXT":
            v.error("semantic.text_filter.unique", "UNIQUE is only available with positive WITH TEXT", field)
        if key == "INSIDE OF CELL":
            cell = field.arguments[0]
            if isinstance(cell, ast.LayerRef) and "*" in cell.name:
                v.error("semantic.text_filter.cell_pattern", "Quote a cell wildcard", cell)
            if isinstance(cell, ast.StringLiteral) and cell.value.startswith(("/","!/")):
                pattern = cell.value[cell.value.index("/")+1:]
                if pattern.endswith("/") and (len(pattern[:-1])-len(pattern[:-1].rstrip("\\")))%2==0:
                    v.warning("semantic.text_filter.regex_delimiter", "A cell regex has no closing slash delimiter", cell)
        seen.add(key)
        order = max(order, _ORDER[key])


def finish(v, statements):
    if not v.layout_place_paths:
        return
    for field, path in v.text_depths:
        status = v.symbol_table.cover(v.layout_place_paths, path)
        if status in {Availability.DEFINITE, Availability.CONDITIONAL}:
            report = v.error if status == Availability.DEFINITE else v.warning
            report("semantic.text_filter.place_cell", "DEPTH cannot be used with LAYOUT PLACE CELL", field)
