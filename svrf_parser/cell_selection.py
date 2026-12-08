"""Local grammar for INSIDE CELL and NOT INSIDE CELL filters."""

from . import ast
from .exceptions import ParseError
from .tokens import TokenType as TT


CELL_CLAUSES = {
    "LIST": "literal",
    "WITH LAYER": "layers", "WITH LAYER HIER": "layers", "NOT WITH LAYER": "layers",
    "WITH PROPERTY": "names", "NOT WITH PROPERTY": "names",
    "INSIDE PLACEMENT": "names", "NOT INSIDE PLACEMENT": "names",
    "WITH PLACEMENT PROPERTY": "names", "NOT WITH PLACEMENT PROPERTY": "names",
    **{head: "text" for head in ("WITH_TEXT", "WITH_TEXT MARKER", "WITH_TEXT TEXT_LAYER",
                                 "WITH_TEXT MARKER TEXT_LAYER")},
    **{head: "scalar" for head in ("UNDER", "OVER", "RING", "TOLERANCE_E", "TOLERANCE_R", "TOLERANCE_45")},
    **{head: "flag" for head in ("PRIMARY ONLY", "NOPUSH", "WITH MATCH", "WITH MATCH GOLDEN",
                                 "OVERLAP", "UNMERGED", "WINDOW PRESERVE", "TRUNCATED ALSO", "ENDS")},
    **{prefix + shape: "flag" for prefix in ("", "NOT ")
       for shape in ("CIRCLE", "ANNULUS", "STADIUM", "TEARDROP", "LINEROUTE")},
}

_HEADS = {}
for _head in sorted(CELL_CLAUSES, key=lambda head: -len(head.split())):
    _first, *_rest = _head.split()
    _HEADS.setdefault(_first, []).append((_head, _rest))


def _clause(p, i):
    if p.tokens[i].type == TT.IDENT:
        for head, tail in _HEADS.get(p.tokens[i].value, ()):
            j = i + 1
            for word in tail:
                j = p._next_non_newline_index(j)
                t = p.tokens[j]
                if t.type != TT.IDENT or t.value != word:
                    break
                j += 1
            else:
                return head, j
    return None, i


def argument_role(head, index):
    mode = CELL_CLAUSES[head]
    if mode == "layers" or mode == "text" and head.endswith(" TEXT_LAYER") and index == 0:
        return "layer"
    return "scalar" if mode == "scalar" else "literal"


def _argument(p, mode, stop_tokens, stop_on_newline, *, required=False):
    i = p._next_non_newline_index()
    t, seg = p.tokens[i], p._segmenter
    if seg.starts_assignment_at(i) or seg.starts_rule_check_at(i, "top") or _clause(p, i)[0]:
        return None
    next_clause = False
    if i != p.pos and t.type in {TT.IDENT, TT.NUMBER, TT.STRING}:
        end = seg.scan_name_end(i)
        if end is not None and p.tokens[end-1].type != TT.NEWLINE:
            next_clause = _clause(p, end)[0] is not None
            if not required and seg.infix_after_input(end) and not next_clause:
                return None
    if t.type == TT.IDENT:
        if (t.value in seg.config.infix_words or t.value == "NOT" or seg.starts_operation_at(i)
                or i != p.pos and seg.starts_line_statement_at(i) and not (required and next_clause)):
            return None
    elif t.type not in {TT.NUMBER, TT.STRING}:
        if t.type != TT.SYMBOL or not (
                mode == "text" and t.value == "?" or mode == "scalar" and t.value in {"(", "[", "+", "-", "$"}):
            return None
    p.pos = i
    if mode == "text":
        return p._parse_text_filter(stop_tokens, stop_on_newline)
    if mode == "scalar":
        return p._parse_expression(50, stop_tokens, stop_on_newline, context="scalar")
    if t.type == TT.NUMBER and mode != "layers":
        return p._finish_node(ast.LayerRef(name=p._parse_name(preserve_case=True)), i)
    return p._parse_selection_name(stop_tokens, stop_on_newline)


def parse_cell(p, op, left, loc, stop_tokens, stop_on_newline):
    start = p._expression_start
    operands = [] if left is None else [left]
    modifiers = []
    if left is None:
        i = p._next_non_newline_index()
        if (p._can_start_expression_token(p.tokens[i]) and not _clause(p, i)[0]
                and not p._segmenter.starts_assignment_at(i) and not p._segmenter.starts_rule_check_at(i, "top")
                and not (i != p.pos and p._segmenter.starts_line_statement_at(i))):
            p.pos = i
            operands.append(p._parse_expression(50, stop_tokens, stop_on_newline, context="layer"))
    while operands:
        value = _argument(p, "names", stop_tokens, stop_on_newline)
        if value is None:
            break
        operands.append(value)
    while True:
        i = p._next_non_newline_index()
        head, end = _clause(p, i)
        if not head or p._segmenter.starts_assignment_at(end - 1) or p._segmenter.starts_rule_check_at(end - 1, "top"):
            break
        p.pos = end
        mode = CELL_CLAUSES[head]
        if mode == "flag":
            modifiers.append(head)
            continue
        values = []
        while True:
            text_layer = mode == "text" and head.endswith(" TEXT_LAYER") and not values
            v = _argument(p, "layers" if text_layer else mode, stop_tokens, stop_on_newline,
                          required=not values or mode == "text")
            if v is None:
                if not values or mode == "text":
                    t = p.tokens[end - 1]
                    raise ParseError(f"Expected an argument for {head}", t.line, t.col, t)
                break
            values.append(v)
            if not text_layer and mode not in {"names", "layers"}:
                break
        modifiers.append(p._finish_node(ast.CellFilter(head, values), i))
    return p._finish_node(ast.DRCOp(op=op, operands=operands, modifiers=modifiers, **loc), start)
