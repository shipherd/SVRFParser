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


def _complete_field(p, i):
    key = _field(p, i)
    if key in {None, "UNIQUE", "INSIDE"}:
        return key
    j = p._next_non_newline_index(i+1)
    if key == "DEPTH":
        return key if p.tokens[j].raw in p._segmenter.config.comparison_symbols else None
    return key if head(p, j, _TAIL[key]) else None


def _text_end(p, i):
    return (_complete_field(p, i) is not None or p._field_definition(i)
            or p.tokens[i].type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT}
            or p.tokens[i].raw in {"}", ")"}
            or p.tokens[i-1].type == T.NEWLINE and (match_tokens(p.tokens, i) is not None or _next_infix(p, i)))


def _command_name(p, i, *, allow_next=False):
    """A command starter need not form a command in a name slot."""
    t = p.tokens[i]
    if t.type != T.IDENT:
        return False
    if p.tokens[i+1].raw in {":", "::"}:
        return True
    config = p._segmenter.config
    compound = t.value in {"PATH", "WITH", "EXPAND", "CONVEX", "COINCIDENT"}
    if compound:
        if p._segmenter.expression_head(i)[0]:
            return False
    elif t.value != "TRACE" and (t.value not in config.directive_heads
                                 or t.value in config.expression_like_directive_heads):
        return False
    match = match_tokens(p.tokens, i)
    if not match and not compound:
        return True
    j = p._next_non_newline_index(i+1)
    if match and match[1] > i+1:
        # TEXT/PORT/LAYOUT DEPTH take a value, not a comparison. Likewise
        # LAYOUT/SOURCE CASE take YES or NO, never SENSITIVE.
        return match[1] == j+1 and _complete_field(p, j) in {"DEPTH", "CASE"}
    # TEXT needs two coordinates. A selection name can have one more
    # operand before its selectors or the next statement.
    if match and t.value != "TEXT":
        return False
    if _text_end(p, j):
        return True
    end = p._segmenter.scan_name_end(j) if allow_next else None
    return end is not None and _text_end(p, end)


def _continues_name(p, i, cell):
    if _command_name(p, i, allow_next=not cell):
        return True
    if p.tokens[i+1].type != T.NEWLINE:
        return False
    match = match_tokens(p.tokens, i)
    if match and match[1] > i+1:
        return False
    j = p._next_non_newline_index(i+1)
    return (_complete_field(p, j) or
            p.tokens[j].type in {T.IDENT, T.NUMBER, T.STRING} and not p._field_definition(j)
            and _complete_field(p, p._next_non_newline_index(j+1)))


def _name(p, cell, stop_tokens, stop_on_newline):
    i = p._next_non_newline_index()
    t = p.tokens[i]
    if not cell and _complete_field(p, i) not in {None, "UNIQUE"}:
        return None
    if (p._field_definition(i) or i != p.pos and
            (_next_infix(p, i) or p._field_starts_statement(i) and not _continues_name(p, i, cell))):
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


def _layer(p, op, first, stop_tokens, stop_on_newline):
    i = p._next_non_newline_index()
    if p._field_definition(i) or _field(p, i):
        return None
    # Do not let the expression parser consume a selector as the operand
    # of an incomplete operation head such as PATH without LENGTH.
    infix = i != p.pos and _next_infix(p, i)
    if not infix and _command_name(p, i, allow_next=first):
        p.pos = i
        return p._finish_node(ast.LayerRef(p._parse_name()), i)
    if first:
        if not p._can_start_expression_token(p.tokens[i]) or i != p.pos and p._field_starts_statement(i):
            return None
        p.pos = i
        return p._parse_expression(50, stop_tokens, stop_on_newline, context="layer")
    if infix:
        return None
    layer = argument(p, HEADS, op, "a text layer", layer=True, optional=True)
    if (layer is None and p.tokens[i].type == T.IDENT and not head(p, i, HEADS)
            and _complete_field(p, p._next_non_newline_index(i+1)) and not match_tokens(p.tokens, i)):
        p.pos = i
        layer = argument(p, HEADS, op, "a text layer", layer=True)
    return layer


def parse(p, op, left, loc, stop_tokens, stop_on_newline):
    args, options = ([] if left is None else [left]), []
    if left is None:
        layer = _layer(p, op, True, stop_tokens, stop_on_newline)
        if layer is not None:
            args.append(layer)
    if args:
        name = _name(p, False, stop_tokens, stop_on_newline)
        if name is not None:
            args.append(name)
            layer = _layer(p, op, False, stop_tokens, stop_on_newline)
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
