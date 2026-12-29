"""Expression-level DRC operation handlers used by Pratt dispatch."""

from __future__ import annotations

from . import ast, edge_selection, push
from .geometry_measure import angle, constrained_angle, convex_edge, locate_measure
from .boolean_geometry import INFIX, later_and, mode_at, parse_and
from .cell_selection import parse_cell
from .exceptions import ParseError
from .keywords import _DRC_MODIFIERS
from .measurement_fields import head, resume_before_field
from .operation_normalizer import normalize_operation_parts
from .operation_schema import CONNECTIVITY_DEPENDENCY
from .sizing import size_steps
from .rectangles import rectangle
from . import text_selection
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType

TT = TokenType

_COMPARISON_SYMBOLS = PARSER_SPEC.table("comparison_symbols")
_MODIFIER_STARTERS = PARSER_SPEC.table("modifier_starters")
_PREFIX_BOOLEAN_OPS = PARSER_SPEC.table("prefix_boolean_ops")
_CELL_MODIFIERS = frozenset({
    "LIST", "PRIMARY", "NOPUSH", "WITH", "NOT", "UNDER", "OVER", "RING",
    "OVERLAP", "UNMERGED", "WINDOW", "WITH_TEXT", "CIRCLE", "TOLERANCE_E",
    "ANNULUS", "STADIUM", "TOLERANCE_R", "TOLERANCE_45", "TEARDROP",
    "TRUNCATED", "LINEROUTE", "ENDS",
})


class OperationExpressionParserMixin:
    """Nud/led handlers for operation-like expressions."""

    def _parse_text_selection_nud(self, token, loc, stop_tokens, stop_on_newline):
        del token
        return self._parse_text_selection(None, loc, stop_tokens, stop_on_newline)

    def _parse_text_selection_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp
        return self._parse_text_selection(left, loc, stop_tokens, stop_on_newline)

    def _parse_selection_name(self, stop_tokens, stop_on_newline):
        token = self._cur()
        if token.type == TT.IDENT:
            start = self.pos
            name = self._parse_name(preserve_case=True)
            return self._finish_node(ast.LayerRef(name=name, **self._loc(token)), start)
        return self._parse_expression(50, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline, context="modifier")

    def _parse_text_filter(self, stop_tokens, stop_on_newline):
        start = self.pos
        token = self._cur()
        end = start
        has_wildcard = False
        while end < len(self.tokens):
            part = self.tokens[end]
            if part.type not in {TT.IDENT, TT.NUMBER} and not (part.type == TT.SYMBOL and part.value == "?"):
                break
            if end > start and part.offset != self.tokens[end - 1].end_offset:
                break
            has_wildcard |= "?" in str(part.raw)
            end += 1
        if has_wildcard:
            self.pos = end
            value = "".join(str(part.raw) for part in self.tokens[start:end])
            return self._finish_node(ast.StringLiteral(value=value, **self._loc(token)), start)
        return self._parse_selection_name(stop_tokens, stop_on_newline)

    def _parse_net_names_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        return self._parse_net_names(left, loc, stop_tokens, stop_on_newline)

    def _parse_net_names(self, left, loc, stop_tokens, stop_on_newline):
        start = self._expression_start
        if left is not None:
            self._finish_node(left, start)
        op = " ".join(self._consume_expression_head())
        operands = [left] if left is not None else []
        seg = self._segmenter
        if left is None:
            i = self._next_non_newline_index()
            if (self._can_start_expression_token(self.tokens[i]) and not seg.starts_assignment_at(i)
                    and not seg.starts_rule_check_at(i, "top") and not (i != self.pos and seg.starts_line_statement_at(i))):
                self.pos = i
                operands.append(self._parse_expression(50, stop_tokens, stop_on_newline, context="layer"))
        while operands:
            i = self._next_non_newline_index()
            token = self.tokens[i]
            if token.type not in {TT.IDENT, TT.NUMBER, TT.STRING} and not (token.type == TT.SYMBOL and token.value == "?"):
                break
            if seg.starts_line_statement_at(i) or token.type == TT.IDENT and (
                    token.value in seg.config.infix_words or token.value in {"NET", "NOT"} or seg.starts_operation_at(i)):
                break
            if i != self.pos:
                end = seg.scan_name_end(i)
                if end is not None and seg.infix_after_input(end):
                    break
            end = i + 1
            if token.type == TT.STRING:
                value = token.value
            else:
                # The lexer can split a single layout name such as ?Bus??0 into several tokens.
                while end < self.length:
                    part = self.tokens[end]
                    if (part.offset != self.tokens[end-1].end_offset or
                            part.type not in {TT.IDENT, TT.NUMBER} and not (part.type == TT.SYMBOL and part.value == "?")):
                        break
                    end += 1
                if (token.type == TT.SYMBOL and end == i + 1 and len(operands) > 1
                        and self._find_ternary_separator(False, start=end, stop_at_statement=True)[0] is not None):
                    break
                value = "".join(t.raw for t in self.tokens[i:end])
            self.pos = end
            operands.append(self._finish_node(ast.StringLiteral(value=value), i))
        return self._finish_node(ast.DRCOp(op=op, operands=operands, **loc), start)

    def _parse_text_selection(self, left, loc, stop_tokens, stop_on_newline):
        op = " ".join(self._consume_expression_head())
        return text_selection.parse(self, op, left, loc, stop_tokens, stop_on_newline)

    def _parse_cell_selection_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp
        left_end = self.pos
        op = " ".join(self._consume_expression_head())
        if op in {"INSIDE CELL", "NOT INSIDE CELL"}:
            self._finish_node(left, self._expression_start, left_end)
        return self._parse_cell_selection(op, left, loc, stop_tokens, stop_on_newline)

    def _parse_cell_selection(self, op, left, loc, stop_tokens, stop_on_newline):
        if op in {"INSIDE CELL", "NOT INSIDE CELL"}:
            return parse_cell(self, op, left, loc, stop_tokens, stop_on_newline)
        operands = [] if left is None else [left]
        if left is None and self._can_start_expression_token():
            operands.append(self._parse_expression(50, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline))
        while self._can_start_expression_token():
            token = self._cur()
            if token.type == TT.IDENT and token.value in _CELL_MODIFIERS:
                break
            if self._segmenter.starts_operation_at(self.pos):
                break
            operands.append(self._parse_selection_name(stop_tokens, stop_on_newline))
        modifiers = []
        if self._cur().type == TT.IDENT and self._cur().value in _CELL_MODIFIERS:
            modifiers = self._parse_operation_modifiers(_CELL_MODIFIERS)
        return normalize_operation_parts(op, operands=operands, modifiers=modifiers, strategy="cell_selection", location=loc)

    def _parse_reordered_boolean(self, left, rbp, stop_tokens, stop_on_newline):
        first = self._cur()
        if (not self._can_start_expression_token() or first.type == TT.IDENT and first.value in INFIX):
            return None
        # SVRF permits operands on either side of a Boolean primary keyword.
        depth = 0
        end = self.pos
        while end < len(self.tokens):
            token = self.tokens[end]
            if token.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT}:
                return None
            if token.type == TT.NEWLINE and stop_on_newline:
                return None
            if token.type == TT.SYMBOL:
                if token.value == "(":
                    depth += 1
                elif token.value == ")" and depth:
                    depth -= 1
                elif depth == 0:
                    return None
            if depth == 0 and token.type == TT.IDENT:
                if token.value in _PREFIX_BOOLEAN_OPS:
                    break
                if self._expression_context == "layer" and mode_at(self, end)[0]:
                    head = later_and(self, end)
                    if head is not None and rbp < 20:
                        return parse_and(self, left, head, stop_tokens, stop_on_newline)
                    return None
                if token.value == "NOT" and self._expression_context == "layer" and self._segmenter.expression_head(end)[0] is None:
                    break
                if self._segmenter.starts_assignment_at(end) or self._segmenter.starts_operation_at(end):
                    return None
            end += 1
        else:
            return None
        if INFIX[self.tokens[end].value] <= rbp:
            return None
        if self.tokens[end].value == "AND" and self._expression_context == "layer":
            return parse_and(self, left, end, stop_tokens, stop_on_newline)
        operands = [left]
        while self.pos < end:
            self._skip_newlines()
            operands.append(self._parse_expression(50, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline))
        op = self._advance()
        while (op.value != "NOT" and self._can_start_expression_token() and
               not (self._cur().type == TT.IDENT and self._cur().value in INFIX) and
               not self._at_statement_boundary("rule", allow_same_line_statement=False)):
            operands.append(self._parse_expression(35, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline))
        return self._build_prefix_boolean_result(op, operands)

    def _push_steps(self):
        loc = self._loc(self._advance())
        layer = None
        fields, sites, seen = [], [], set()
        while True:
            i = self._next_non_newline_index()
            if not head(self, i, push.FIELDS):
                if layer is not None:
                    break
                resume_before_field(self, 1, push.WORDS)
                layer = yield from self._layer_argument_steps(push.FIELDS, "PUSH", "an input layer", keep_next=True)
                continue
            if layer is not None and i != self.pos and self._segmenter.starts_infix_line(i):
                break
            key = self.tokens[i].value
            group = "mode" if key in {"LIGHT", "MEDIUM"} else key
            if group in seen:
                self._field_error("Repeated or conflicting PUSH option: " + key, i)
            seen.add(group)
            self.pos = i + 1
            if key == "LOCATE":
                if self.tokens[self._next_non_newline_index()].raw == "(":
                    target = yield from self._layer_argument_steps(push.WORDS, "PUSH LOCATE", "a target layer",
                                                                   keep_next=True)
                else:
                    target = push._target(self)
                field = self._finish_node(ast.GeometryOption(key, [target]), i)
                fields.append(field)
                sites.append(field)
            else:
                fields.append(key)
                sites.append(self._finish_node(ast.AstNode(), i))
        if not fields:
            return ast.UnaryOp("PUSH", layer, **loc)
        result = ast.DRCOp("PUSH", [layer], [], fields, **loc)
        result._modifier_sites = tuple(sites)
        return result

    def _parse_unary_ident_nud(self, token, loc, stop_tokens, stop_on_newline):
        if token.value == "COPY" and self._expression_context == "layer":
            i = self._next_non_newline_index(self.pos+1)
            seg = self._segmenter
            named = seg.starts_assignment_at(i) or seg.starts_rule_check_at(i, "top")
            if (not self._can_start_expression_token(self.tokens[i]) or named or i > self.pos+1 and
                    seg.starts_line_statement_at(i) and not seg.starts_operation_at(i)):
                stop = i if named and i == self.pos+1 else None
                raise ParseError("Expected a layer after COPY", token.line, token.col, token,
                                 recovery_end=stop, recovery_limit=stop)
            self.pos = i
            operand = yield self._expression_steps(50, stop_tokens, stop_on_newline)
            return ast.UnaryOp(op="COPY", operand=operand, **loc)
        if token.value == "PUSH":
            return (yield from self._push_steps())
        if token.value in {"HOLES", "DONUT"}:
            start = self._advance()
            operand = yield self._expression_steps(50, stop_tokens, stop_on_newline)
            if (
                self._cur().type == TT.IDENT and self._cur().value in (_MODIFIER_STARTERS | _DRC_MODIFIERS)
            ) or (
                self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS
            ):
                modifiers = self._parse_operation_modifiers()
                return normalize_operation_parts(
                    start.value,
                    operands=[operand],
                    modifiers=modifiers,
                    strategy="unary_ident",
                    location=loc,
                )
            return ast.UnaryOp(op=start.value, operand=operand, **loc)
        self._advance()
        operand = yield self._expression_steps(50, stop_tokens, stop_on_newline)
        if (token.value == "NOT" and self._expression_context == "layer" and self._can_start_expression_token()
                and not (self._cur().type == TT.IDENT and self._cur().value in INFIX)
                and not self._segmenter.starts_line_statement_at(self.pos)):
            right = yield self._expression_steps(50, stop_tokens, stop_on_newline, context="layer")
            return ast.BinaryOp(op="NOT", left=operand, right=right, **loc)
        return ast.UnaryOp(op=token.value, operand=operand, **loc)

    def _find_ternary_separator(self, compact_only, *, start=None, stop_at_statement=False):
        # A tight colon may belong to a qualified name. Prefer a separate colon
        # at the same nesting level; fall back to A?B:C when there is none.
        depth = nested = separated = control_depth = 0
        fallback = None
        saw_separated = False
        for i in range(self.pos if start is None else start, self._ternary_separator if self._ternary_separator is not None else self.length):
            t = self.tokens[i]
            if self._expression_context == "dfm_property" and t.type == TT.PREPROCESSOR:
                if t.value in {"#IFDEF","#IFNDEF","#IFDEF_EXP"}:
                    control_depth += 1
                elif not control_depth:
                    break
                elif t.value == "#ENDIF":
                    control_depth -= 1
                continue
            if control_depth and t.type != TT.EOF:
                continue
            if t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT}:
                break
            if stop_at_statement and not depth and t.type == TT.NEWLINE and self._starts_line_statement_at(self._next_non_newline_index(i)):
                break
            if t.type != TT.SYMBOL:
                continue
            if t.value in {"(", "["}:
                depth += 1
            elif t.value in {")", "]"}:
                if not depth:
                    break
                depth -= 1
            elif not depth:
                if t.value in {",", "}"}:
                    break
                if t.value == "?":
                    nested += 1
                    separated += 1
                if t.value != ":":
                    continue
                if fallback is None:
                    if nested:
                        nested -= 1
                    else:
                        fallback = i
                        if compact_only:
                            return i, True
                before, after = self.tokens[i-1], self.tokens[i+1]
                if (before.type == TT.IDENT and after.type in {TT.IDENT, TT.NUMBER, TT.STRING}
                        and before.end_offset == t.offset and t.end_offset == after.offset):
                    continue
                saw_separated = True
                if not separated:
                    return i, False
                separated -= 1
        return fallback, compact_only or not saw_separated

    def _parse_ternary_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        frames = []
        current_left = left
        current_loc = loc
        compact_only = False

        while True:
            question = self.pos
            self._advance()
            self._skip_newlines()
            outer = self._ternary_separator
            self._ternary_separator, compact_only = self._find_ternary_separator(compact_only)
            try:
                then_expr = yield self._expression_steps(0, stop_tokens | {":"}, stop_on_newline)
            finally:
                self._ternary_separator = outer
            self._skip_newlines()
            self._expect(TT.SYMBOL, ":")
            self._skip_newlines()
            else_expr = yield self._expression_steps(lbp, stop_tokens, stop_on_newline)
            frames.append((current_left, then_expr, current_loc, question))
            if self._at(TT.SYMBOL, "?") and self._led_binding_power() == lbp:
                current_left = else_expr
                current_loc = self._loc(self._cur())
                continue
            result = else_expr
            for cond_expr, then_branch, frame_loc, question in reversed(frames):
                arms = ast.BinaryOp(op=":", left=then_branch, right=result, **frame_loc)
                self._finish_node(arms, question)
                result = ast.BinaryOp(
                    op="?:",
                    left=cond_expr,
                    right=arms,
                    **frame_loc,
                )
                result.set_span(cond_expr.line, cond_expr.col, arms.end_line, arms.end_col,
                                cond_expr.start_offset, arms.end_offset,
                                ast._span_text(self.source_text, cond_expr.start_offset, arms.end_offset))
            return result

    def _parse_symbol_binary_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        op = self._advance().value
        self._consume_rhs_newlines()
        right = yield self._expression_steps(lbp, stop_tokens, stop_on_newline)
        return ast.BinaryOp(op=op, left=left, right=right, **loc)

    def _parse_constraint_led(self, left, loc):
        if isinstance(left, ast.UnaryOp) and left.op == "ANGLE":
            return constrained_angle(self, left, loc)
        constraints = self._parse_constraints()
        if self._cur().type == TT.IDENT and self._cur().value in _MODIFIER_STARTERS:
            nodal = CONNECTIVITY_DEPENDENCY.get(getattr(left, "op", "")) == "filter"
            modifiers = self._parse_operation_modifiers(connectivity_filter=nodal)
        else:
            modifiers = self._consume_constraint_modifiers()
        return ast.ConstrainedExpr(expr=left, constraints=constraints, modifiers=modifiers, **loc)

    def _parse_constraint_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp, stop_tokens, stop_on_newline
        return self._parse_constraint_led(left, loc)

    def _parse_net_interact_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        self._consume_expression_head()
        self._consume_rhs_newlines()
        operands = [left]
        if self._can_start_expression_token() and not self._at_statement_boundary("rule", allow_same_line_statement=True):
            operands.append(self._parse_expression(lbp, stop_tokens, stop_on_newline, context="layer"))
        return ast.DRCOp(op="NET INTERACT", operands=operands, constraints=self._parse_constraints(), **loc)

    def _parse_with_led(self, left, loc, stop_tokens, stop_on_newline):
        op_parts = self._consume_expression_head()
        op_name = " ".join(op_parts)
        if op_name in edge_selection.COUNT:
            return edge_selection.parse_infix_count(self, op_name, left, loc)
        right = None
        if (
            self._can_start_expression_token()
            and not (self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS)
            and not self._at_statement_boundary("rule", allow_same_line_statement=False)
        ):
            self._consume_rhs_newlines()
            right = self._parse_expression(35, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline)
        expr = ast.BinaryOp(op=op_name, left=left, right=right, **loc)
        # A constraint wraps the binary expression before the outer reduction finishes it.
        self._finish_node(expr, self._expression_start)
        if self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS:
            return self._parse_constraint_led(expr, loc)
        if self._cur().type == TT.IDENT and self._cur().value in _MODIFIER_STARTERS:
            modifiers = self._parse_operation_modifiers()
            return normalize_operation_parts(
                op_name,
                operands=[left, right],
                modifiers=modifiers,
                strategy="with_modifier",
                location=loc,
            )
        return expr

    def _parse_with_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp
        return self._parse_with_led(left, loc, stop_tokens, stop_on_newline)

    def _parse_holes_or_donut_led(self, left, loc):
        op = self._advance().value
        if self._cur().type == TT.IDENT and self._cur().value in (_MODIFIER_STARTERS | _DRC_MODIFIERS):
            modifiers = self._parse_operation_modifiers()
            return normalize_operation_parts(
                op,
                operands=[left],
                modifiers=modifiers,
                strategy="postfix_unary",
                location=loc,
            )
        return ast.UnaryOp(op=op, operand=left, **loc)

    def _parse_holes_or_donut_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp, stop_tokens, stop_on_newline
        return self._parse_holes_or_donut_led(left, loc)

    def _parse_size_led(self, left, loc):
        self._advance()
        return size_steps(self, loc, left)

    def _parse_size_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp, stop_tokens, stop_on_newline
        return self._parse_size_led(left, loc)

    def _parse_rectangle_led(self, left, loc):
        op = " ".join(self._consume_expression_head())
        return rectangle(self, op, loc, left)

    def _parse_rectangle_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp, stop_tokens, stop_on_newline
        return self._parse_rectangle_led(left, loc)

    def _parse_expand_or_convex_edge_led(self, left, token, loc):
        self._consume_expression_head()
        if token.value == "EXPAND":
            return self._parse_directional_geometry(token, "EXPAND EDGE", left=left)
        return convex_edge(self, loc, left)

    def _parse_expand_or_convex_edge_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp, stop_tokens, stop_on_newline
        return self._parse_expand_or_convex_edge_led(left, self._cur(), loc)

    def _parse_measurement_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp, stop_tokens, stop_on_newline
        op = self._advance().value
        if op == "ANGLE":
            return angle(self, left)
        expr = ast.UnaryOp(op=op, operand=left, **loc)
        if self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS:
            locate_measure(self, expr, self.pos-1, left)
            constraints = self._parse_constraints()
            return ast.ConstrainedExpr(expr=expr, constraints=constraints, modifiers=[], **loc)
        return expr

    def _parse_edge_binary_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp
        edge_op = self._consume_expression_head()
        self._expect_compound_layer(edge_op)
        right = self._parse_expression(30, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline)
        return self._finish_edge_binary(edge_op, left, right, loc)

    def _parse_not_compound_led(self, left, loc, stop_tokens, stop_on_newline):
        words = self._consume_expression_head()
        op = " ".join(words)
        if op == "NOT ANGLE":
            return ast.UnaryOp("NOT", angle(self, left), **loc)
        self._expect_compound_layer(words)
        right = self._parse_expression(30, stop_tokens=stop_tokens, stop_on_newline=stop_on_newline)
        if words[-1] == "EDGE":
            return self._finish_edge_binary(words, left, right, loc)
        if op == "NOT INTERACT" and self._at_ident("SINGULAR"):
            return normalize_operation_parts("NOT INTERACT", operands=[left, right], modifiers=self._parse_operation_modifiers(),
                                             strategy="not_compound_led", location=loc)
        return ast.BinaryOp(op=op, left=left, right=right, **loc)

    def _parse_not_compound_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        del lbp
        return self._parse_not_compound_led(left, loc, stop_tokens, stop_on_newline)

    def _parse_generic_infix_led(self, left, lbp, loc, stop_tokens, stop_on_newline):
        if self._at_ident("AND") and self._expression_context == "layer":
            return parse_and(self, left, self.pos, stop_tokens, stop_on_newline)
        op = self._advance().value
        if op in _PREFIX_BOOLEAN_OPS and self._cur().type == TT.NEWLINE:
            rhs = self._next_non_newline_index()
            if self._segmenter.boolean_rhs_at(rhs, grouped=not stop_on_newline):
                self.pos = rhs
        else:
            self._consume_rhs_newlines()
        if op in _PREFIX_BOOLEAN_OPS and not self._can_start_expression_token():
            return ast.UnaryOp(op=op, operand=left, **loc)
        right = yield self._expression_steps(lbp, stop_tokens, stop_on_newline)
        result = ast.BinaryOp(op=op, left=left, right=right, **loc)
        if self._cur().type == TT.IDENT and self._cur().value in _MODIFIER_STARTERS:
            modifiers = self._parse_operation_modifiers()
            result = normalize_operation_parts(
                op,
                operands=[left, right],
                modifiers=modifiers,
                strategy="generic_infix_modifier",
                location=loc,
            )
        if op in _PREFIX_BOOLEAN_OPS:
            while (self._can_start_expression_token() and not (self._cur().type == TT.IDENT and self._cur().value in INFIX)
                   and not self._at_statement_boundary("rule", allow_same_line_statement=False)):
                # This reduction becomes a child before the Pratt loop sees it.
                self._finish_node(result, self._expression_start)
                extra = yield self._expression_steps(lbp, stop_tokens, stop_on_newline)
                result = ast.BinaryOp(op=op, left=result, right=extra, **loc)
        return result

    def _parse_generic_infix_led_from_schema(self, left, lbp, loc, stop_tokens, stop_on_newline):
        return self._parse_generic_infix_led(left, lbp, loc, stop_tokens, stop_on_newline)
