"""Pratt expression parsing subsystem shared by the live parser."""

from __future__ import annotations

from types import GeneratorType

from . import ast, directional_sizing, extents, neighbor, offgrid, single_layer_selection, width_selection
from .operation_sites import led_primary
from .boolean_geometry import MODE_WORDS, later_and, mode_at, parse_and, standalone_inputs
from .property_fields import OPENERS as PROPERTY_CONTROLS, property_atom, property_choice
from .exceptions import NestingLimitError, ParseError
from .parser_steps import run_steps
from . import dfm_edge_geometry, edge_selection, layout_extents, transforms
from .measurement_fields import argument, keep_infix_line, no_extra_field, reject_bracket_field
from .sizing import postfix_across_newline, reject_extra_by
from . import dfm_size
from . import push
from . import rectangles
from .expression_schema import (
    LED_EXPRESSION_SCHEMA_REGISTRY,
    PREFIX_EXPRESSION_SCHEMA_REGISTRY,
)
from .keywords import _DRC_MODIFIERS
from .command_dictionary import DRAWN_CHECKS, OP_STARTS, match_tokens
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType

TT = TokenType

# The native default counts the enclosing statement and the root expression.
_MAX_EXPRESSION_DEPTH = 256 - 1

_MEASUREMENT_OPS = PARSER_SPEC.table("measurement_ops")
_UNARY_OPS = PARSER_SPEC.table("unary_ops")
_PREFIX_BOOLEAN_OPS = PARSER_SPEC.table("prefix_boolean_ops")
_GENERIC_PREFIX_OPS = PARSER_SPEC.table("generic_prefix_ops")
_COMPARISON_SYMBOLS = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC_BP = PARSER_SPEC.table("arithmetic_bp")
_INFIX_BP = PARSER_SPEC.table("infix_bp")
_MODIFIER_STARTERS = PARSER_SPEC.table("modifier_starters")
_FUNCTION_LIKE_NAMES = PARSER_SPEC.table("function_like_names")


class ExpressionParserMixin:
    """Pratt expression dispatcher.

    The mixin intentionally delegates SVRF-specific operations back to the
    concrete parser. This keeps one live parse path while separating generic
    expression dispatch from statement-family parsing.
    """

    _expression_depth = 0

    def _parse_expression(self, rbp=0, stop_tokens=None, stop_on_newline=True, *, context=None):
        try:
            return run_steps(self._expression_steps(rbp, stop_tokens, stop_on_newline, context=context))
        except RecursionError:
            # Specialized operation parsers can still call back into the Pratt parser.
            raise NestingLimitError(self._cur()) from None

    def _expression_steps(self, rbp=0, stop_tokens=None, stop_on_newline=True, *, context=None):
        if self._expression_depth >= _MAX_EXPRESSION_DEPTH:
            raise NestingLimitError(self._cur())
        self._expression_depth += 1
        previous_context = self._expression_context
        previous_start, self._expression_start = self._expression_start, self.pos
        if context is not None:
            self._expression_context = context
        try:
            return (yield from self._parse_pratt_expression(rbp, stop_tokens, stop_on_newline))
        finally:
            self._expression_context = previous_context
            self._expression_start = previous_start
            self._expression_depth -= 1

    def _layer_argument_steps(self, fields, op, label, *, keep_next=False):
        # As in SIZE, suspend for nested operations and groups. Leave ambiguous
        # wrapped names and missing operands to the shared field reader.
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if t.raw == "(" or (i == self.pos and t.type == TT.IDENT and t.value not in fields
                            and not self._field_definition(i)):
            if keep_next:
                keep_infix_line(self, i, op, label)
            self.pos = i
            return (yield self._expression_steps(50, context="layer"))
        return argument(self, fields, op, label, layer=True, keep_next=keep_next)

    def _parse_pratt_expression(self, rbp, stop_tokens, stop_on_newline):
        start = self.pos
        stop_tokens = stop_tokens or set()
        if not stop_on_newline:
            self._skip_newlines()
        # A new assignment ends an ungrouped layer expression even if the
        # preceding operator still needs an operand. Recover at the name.
        elif (rbp and not stop_tokens and self._expression_context == "layer"
              and start and self.tokens[start-1].raw in _ARITHMETIC_BP
              and self._cur().type == TT.IDENT and self._segmenter.starts_assignment_at(start)):
            self._field_error("Unexpected token '' in expression")
        left = self._nud(stop_tokens, stop_on_newline)
        if isinstance(left, GeneratorType):
            left = yield from left
        if rbp == 0 and self._expression_context == "layer" and isinstance(left, ast.UnaryOp) and left.op == "FLATTEN":
            no_extra_field(self, "FLATTEN")
        if rbp == 0 and isinstance(left, ast.DRCOp) and left.op == "DFM OR" and self._cur().raw == "[":
            reject_bracket_field(self, "A DFM OR modifier")
        if rbp == 0 and isinstance(left, ast.DRCOp) and (left.op in transforms.OPS or left.op in layout_extents.OPS):
            transforms.check_transform_tail(self, left.op)
        if rbp == 0 and isinstance(left, ast.DRCOp) and (left.op in dfm_edge_geometry.OPS or left.op == rectangles.FILL or left.op in DRAWN_CHECKS):
            no_extra_field(self, left.op)
            if left.op in DRAWN_CHECKS and self._cur().raw == "[":
                reject_bracket_field(self, left.op)
        if rbp == 0 and isinstance(left,(ast.BinaryOp,ast.ConstrainedExpr)):
            base = left.expr if isinstance(left,ast.ConstrainedExpr) else left
            if isinstance(base,ast.BinaryOp) and base.op == "STAMP":
                no_extra_field(self,"STAMP")
        if rbp == 0 and isinstance(left, ast.DRCOp) and left.op in {"OFFGRID", "OFFGRID DIRECTIONAL"}:
            offgrid.check_tail(self)
        while True:
            # A subsequent operator nests this reduction, so finish its own range now.
            self._finish_node(left, start)
            token = self._cur()
            if not rbp and self._expression_context == "layer" and isinstance(left, (ast.BinaryOp, ast.DRCOp, ast.ConstrainedExpr)):
                edge_selection.check_tail(self, left)
            if rbp < 50 and self._expression_context == "layer":
                i = self._next_non_newline_index() if token.type == TT.NEWLINE else self.pos
                if rbp < 35 and (self._neighbors[0] or self._selections[0]):
                    family = neighbor
                    primary = led_primary(self, i, start, left, self._neighbors, family)
                    if primary is None:
                        family = single_layer_selection
                        primary = led_primary(self, i, start, left, self._selections, family)
                    if primary is not None:
                        if primary == -1:
                            break
                        self.pos = i
                        left = family.parse(self, primary, left)
                        continue
                if rbp < 35 and (self.tokens[i].value in width_selection.START or self.tokens[i].raw in _COMPARISON_SYMBOLS):
                    if width_selection.separate_row(self, i):
                        break
                    primary = width_selection.primary_at(self, i, left=True)
                    if primary is not None:
                        self.pos = i
                        left = width_selection.parse(self, primary, left)
                        continue
                if self.tokens[i].type == TT.IDENT and self.tokens[i].value in extents.WORDS:
                    if extents.separate_row(self, i):
                        break
                    primary = extents.primary_at(self, i, left=True)
                    if primary is not None:
                        self.pos = i
                        left = extents.parse(self, primary, left)
                        continue
                if rbp < 35 and self.tokens[i].type == TT.IDENT and self.tokens[i].value in directional_sizing.WORDS:
                    primary = directional_sizing.primary_at(self, i, left=True)
                    if primary is not None:
                        self.pos = i
                        left = directional_sizing.parse(self, primary, left)
                        continue
                if self.tokens[i].type == TT.IDENT and self.tokens[i].value in push.WORDS:
                    primary = push.primary_at(self, i, left=True)
                    if primary is not None:
                        self.pos = i
                        left = push.parse(self, primary, left)
                        continue
            if not rbp and isinstance(left, ast.DRCOp) and left.op == "EXTENTS":
                extents.check_tail(self)
            if not rbp and isinstance(left, ast.DRCOp) and left.op == dfm_size.OP:
                dfm_size.check_tail(self)
            if not rbp and isinstance(left, ast.DRCOp) and left.op in width_selection.OPS:
                width_selection.check_tail(self, left.op)
            if not rbp and isinstance(left, ast.DRCOp) and left.op in single_layer_selection.OPS:
                single_layer_selection.check_tail(self, left.op)
            if token.type == TT.NEWLINE:
                if rbp < 35 and self._expression_context == "layer":
                    i = self._next_non_newline_index()
                    if self.tokens[i].value == "SIZE" and self.tokens[i].type == TT.IDENT and postfix_across_newline(self, left, i):
                        self.pos = i
                        continue
                if self._consume_expression_continuation_newlines():
                    continue
                if not stop_on_newline:
                    nxt = self._peek_after_newlines()
                    if nxt.type == TT.SYMBOL and (nxt.value in stop_tokens or nxt.value in {"}", "]", ")", ","}):
                        self._skip_newlines()
                        continue
                    if stop_tokens and (nxt.type == TT.IDENT or self._expression_context == "dfm_property"):
                        # A keyword can lead a new check at top level but be infix inside a group.
                        newline = self.pos
                        self._skip_newlines()
                        if self._led_binding_power() > rbp and not self._segmenter.starts_assignment_at(self.pos):
                            continue
                        self.pos = newline
                break
            if token.type in (TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT):
                break
            if token.type == TT.SYMBOL and token.value in stop_tokens:
                break
            if token.type == TT.SYMBOL and token.value in {"}", "]", ")"} and token.value not in stop_tokens:
                break
            if (self._expression_context == "layer" and token.type == TT.IDENT and token.value == "BY"
                    and self._field_definition(self.pos)):
                break
            if (not rbp and token.type == TT.IDENT and token.value == "BY" and isinstance(left, ast.DRCOp)
                    and self._peek().raw not in {":", "::"} and not self._field_definition(self.pos)):
                if left.op == "SIZE":
                    reject_extra_by(self)
                if left.op in rectangles.OPS:
                    rectangles.reject_scalar_by(self)
            if (rbp < 50 and self._expression_context == "layer" and token.type == TT.IDENT and token.value == "COPY"
                    and self._postfix_copy()):
                self._advance()
                left = ast.UnaryOp(op="COPY", operand=left, **self._loc(token))
                continue
            if rbp < 20 and self._expression_context == "layer" and (
                    token.type == TT.SYMBOL and token.value in _COMPARISON_SYMBOLS
                    or token.type == TT.IDENT and token.value in MODE_WORDS and mode_at(self, self.pos)[0]):
                head = later_and(self, self.pos)
                if head is not None:
                    left = parse_and(self, left, head, stop_tokens, stop_on_newline)
                    continue
            if (not rbp and token.raw in _COMPARISON_SYMBOLS and isinstance(left, ast.DRCOp)
                    and (left.op in DRAWN_CHECKS or left.op == "DFM OR")):
                self._field_error(left.op+" has no constraint", self.pos)
            if (not rbp and token.raw in _COMPARISON_SYMBOLS and isinstance(left, (ast.BinaryOp, ast.DRCOp))
                    and left.op in edge_selection.MODES and left.op not in edge_selection.COUNT):
                self._field_error(left.op + " has no constraint", self.pos)
            if (not stop_tokens and self._expression_context == "layer"
                    and token.type == TT.IDENT and token.value in {"NOT", "OR"}
                    and ((not rbp and getattr(left, "op", None) in {"AND", "OR EDGE"})
                         or (rbp == 20 and start and self.tokens[start-1].value == "AND"))):
                _, words, end = self._segmenter.expression_head(self.pos)
                touch = words == ("NOT", "TOUCH", "EDGE")
                if (touch or words == ("OR", "EDGE")) and standalone_inputs(self, end, 2, touch=touch):
                    break
            lbp = self._led_binding_power()
            if lbp <= rbp:
                if rbp < 30 and self._expression_context not in {"modifier", "dfm", "dfm_property"}:
                    reordered = self._parse_reordered_boolean(left, rbp, stop_tokens, stop_on_newline)
                    if reordered is not None:
                        left = reordered
                        continue
                break
            left = self._led(left, lbp, stop_tokens, stop_on_newline)
            if isinstance(left, GeneratorType):
                left = yield from left
        return left

    def _postfix_copy(self):
        # A following layer belongs to a new prefix COPY, not to this expression.
        if self.tokens[self.pos-1].type == TT.NEWLINE:
            return False
        end = self._next_non_newline_index(self.pos+1)
        tail = self.tokens[end]
        if end == self._ternary_separator or tail.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT}:
            return True
        if tail.type == TT.SYMBOL:
            return tail.value in {")", "]", "}", ",", "?"} or tail.value in _COMPARISON_SYMBOLS or tail.value in _ARITHMETIC_BP
        seg = self._segmenter
        return (tail.type == TT.IDENT and tail.value in _INFIX_BP or seg.starts_assignment_at(end)
                or seg.starts_rule_check_at(end, "top") or end > self.pos+1 and
                (seg.starts_line_statement_at(end) or seg.starts_operation_at(end)))

    def _nud(self, stop_tokens, stop_on_newline):
        token = self._cur()
        loc = self._loc(token)
        if (self._expression_context == "layer" and self._selections[0]
                and (token.raw in _COMPARISON_SYMBOLS or token.type == TT.IDENT and token.value in single_layer_selection.START)
                and self._peek().raw not in {":", "::"}):
            primary = single_layer_selection.primary_at(self, self.pos)
            if primary is not None:
                return single_layer_selection.parse(self, primary)
        if (self._expression_context == "layer" and self._neighbors[0]
                and (token.raw in _COMPARISON_SYMBOLS or token.value in neighbor.START)):
            primary = neighbor.primary_at(self, self.pos)
            if primary is not None:
                return neighbor.parse(self, primary)
        if self._expression_context == "layer" and (token.value in width_selection.START or token.raw in _COMPARISON_SYMBOLS):
            primary = width_selection.primary_at(self, self.pos)
            if primary is not None:
                return width_selection.parse(self, primary)
        if self._expression_context == "dfm_property":
            if token.type in (TT.IDENT, TT.STRING):
                return property_atom(self)
            if token.type == TT.PREPROCESSOR and token.value in PROPERTY_CONTROLS:
                return property_choice(self)
        if self._expression_context == "layer" and (
                token.type == TT.SYMBOL and token.value in _COMPARISON_SYMBOLS
                or token.type == TT.IDENT and token.value in MODE_WORDS and mode_at(self, self.pos)[0]):
            head = later_and(self, self.pos)
            if head is not None:
                return parse_and(self, None, head, stop_tokens, stop_on_newline)

        if token.type == TT.NUMBER:
            self._advance()
            return ast.NumberLiteral(value=token.value, **loc)

        if token.type == TT.STRING:
            self._advance()
            return ast.StringLiteral(value=token.value, **loc)

        if token.type == TT.SYMBOL and token.value == "(":
            return self._parse_parenthesized_nud(loc)

        if token.type == TT.SYMBOL and token.value == "[":
            return self._parse_bracket_nud(loc)

        if token.type == TT.SYMBOL and token.value in {"-", "+", "!", "~"}:
            return self._parse_unary_symbol_nud(token.value, loc, stop_tokens, stop_on_newline)

        if token.type == TT.SYMBOL and token.value == "$":
            self._advance()
            name = self._parse_name()
            return ast.LayerRef(name=f"${name}", **loc)

        if token.type == TT.IDENT:
            return self._parse_ident_nud(token, loc, stop_tokens, stop_on_newline)

        raise ParseError(
            f"Unexpected token {token.raw!r} in expression",
            token.line,
            token.col,
            token,
        )

    def _parse_parenthesized_nud(self, loc):
        if self.pos + 6 < self.length and self.tokens[self.pos + 3].value == "(" and self.tokens[self.pos + 6].value == "(":
            chain = self._try_nested_boolean_group()
            if chain is not None:
                return chain
        self._advance()
        return self._group_steps(")", loc)

    def _parse_group_contents(self, close, loc, *, directed=False):
        return run_steps(self._group_steps(close, loc, directed=directed))

    def _group_steps(self, close, loc, *, directed=False):
        start = self.pos
        expr = yield self._expression_steps(0, stop_tokens={close}, stop_on_newline=False,
                                           context="layer" if directed else None)
        closed = isinstance(expr, ast.DRCOp) and expr.op in single_layer_selection.OPS
        if not closed and self._cur().type == TT.IDENT and self._cur().value in (_MODIFIER_STARTERS | _DRC_MODIFIERS):
            modifiers = self._parse_operation_modifiers()
            if isinstance(expr, ast.DRCOp):
                expr = ast.DRCOp(
                    op=expr.op,
                    operands=list(expr.operands),
                    constraints=list(expr.constraints),
                    modifiers=list(expr.modifiers) + list(modifiers),
                    **loc,
                )
            elif isinstance(expr, ast.BinaryOp):
                expr = ast.DRCOp(
                    op=expr.op,
                    operands=[expr.left, expr.right],
                    constraints=[],
                    modifiers=modifiers,
                    **loc,
                )
            elif isinstance(expr, ast.UnaryOp):
                expr = ast.DRCOp(
                    op=expr.op,
                    operands=[expr.operand],
                    constraints=[],
                    modifiers=modifiers,
                    **loc,
                )
        if directed:
            self._finish_node(expr, start)
            if not self._at(TT.SYMBOL, close):
                self._field_error(f"Expected {close} after edge-directed layer")
        self._expect(TT.SYMBOL, close)
        return expr

    def _try_nested_boolean_group(self):
        # Generated decks use A OR (B OR (...)). Explicit parentheses fix
        # the grouping, so these simple layers need no recursive Pratt calls.
        tokens = self.tokens
        reserved = self._segmenter.config.expression_prefix_words | {"CMACRO", "FMACRO"}
        frames = []
        i = self.pos
        while i + 3 < self.length:
            opening, layer, op, rhs = tokens[i:i+4]
            if (opening.type != TT.SYMBOL or opening.value != "(" or layer.type != TT.IDENT
                    or layer.value in reserved or op.type != TT.IDENT or op.value not in {"OR", "AND", "XOR"}):
                return None
            frames.append(i)
            i += 3
            if rhs.type == TT.SYMBOL and rhs.value == "(":
                continue
            if rhs.type != TT.IDENT or rhs.value in reserved:
                return None
            break
        else:
            return None
        end = i + 1 + len(frames)
        if end > self.length or any(t.type != TT.SYMBOL or t.value != ")" for t in tokens[i+1:end]):
            return None
        if self._expression_depth + len(frames) > _MAX_EXPRESSION_DEPTH:
            raise NestingLimitError(self._cur())

        def ref(index):
            return self._finish_node(ast.LayerRef(name=tokens[index].raw.upper()), index, index+1)

        expr = ref(i)
        for close, start in enumerate(reversed(frames), i+1):
            expr = self._finish_node(ast.BinaryOp(op=tokens[start+2].value, left=ref(start+1), right=expr),
                                     start, close+1)
        self.pos = end
        return expr

    def _parse_bracket_nud(self, loc):
        self._advance()
        save = self.pos
        try:
            expr = yield self._expression_steps(0, stop_tokens={"]"}, stop_on_newline=False)
            self._expect(TT.SYMBOL, "]")
            return expr
        except ParseError as exc:
            self.pos = save
            self._check_bracket_fallback(save - 1, exc.token)
            return ast.StringLiteral(value=self._consume_bracket_fallback_text(), **loc)

    def _incomplete_bracket(self, start, delimiter=None):
        # A mismatched parenthesis can extend the statement window past the
        # next operation. Keep the constraint on this row, not the next row.
        i = start
        while self.tokens[i].type not in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT}:
            if self.tokens[i].raw in {"{", "}"}:
                break
            if self.tokens[i].type == TT.NEWLINE:
                if delimiter is not None:
                    break
                i = self._next_non_newline_index(i)
                if self._field_starts_statement(i):
                    break
                continue
            if (delimiter is not None or i > start) and self._field_definition(i):
                break
            i += 1
        token = delimiter or self.tokens[i]
        message = "Incomplete bracket expression" if delimiter is not None else "Expected ]"
        raise ParseError(message, token.line, token.col, token, recovery_end=i, recovery_limit=i)

    def _check_bracket_fallback(self, opening, failed):
        close = self._segmenter.closing_bracket(opening)
        if close is None:
            self._incomplete_bracket(opening + 1)

        # Only reject an expression that reached a premature delimiter.
        # Other failures can be opaque fields or preprocessor-controlled text.
        if failed is None or failed.raw not in {"]", ")"}:
            return
        parens = 0
        previous = self.tokens[opening]
        for i in range(opening + 1, close + 1):
            token = self.tokens[i]
            if token.type == TT.PREPROCESSOR or token.raw in {"{", "}"}:
                return
            if token is failed:
                missing = (previous.raw in _ARITHMETIC_BP or previous.raw in _COMPARISON_SYMBOLS
                           or previous.raw in {"=", "?", ":", ",", "!", "~"})
                if missing or (token.raw == "]" and parens) or (token.raw == ")" and not parens):
                    self._incomplete_bracket(close + 1, token)
                return
            if token.type != TT.NEWLINE:
                previous = token
            if token.raw == "(":
                parens += 1
            elif token.raw == ")" and parens:
                parens -= 1

    def _parse_unary_symbol_nud(self, sign, loc, stop_tokens, stop_on_newline):
        self._advance()
        if sign in {"!", "~"}:
            if sign == "!" and self._expression_context not in {"scalar", "dfm_property"}:
                sign = "NOT"
        elif self._at(TT.SYMBOL, "="):
            self._advance()
            sign += "="
        elif self._cur().type == TT.NEWLINE:
            operand = self._next_non_newline_index()
            token = self.tokens[operand]
            if token.raw == "(" or token.type == TT.NUMBER and not self._field_definition(operand):
                self.pos = operand
        if sign == "-" and self._cur().type == TT.NUMBER:
            value_token = self._advance()
            return ast.NumberLiteral(value=-value_token.value, **loc)
        operand = yield self._expression_steps(35 if sign in {"+=", "-="} else 50, stop_tokens, stop_on_newline)
        return ast.UnaryOp(op=sign, operand=operand, **loc)

    def _collect_prefix_expression_tags(self, token):
        tags = {"layer_ref"}
        if self._peek().type == TT.SYMBOL and self._peek().value in {":", "::"}:
            callable_name, spaced = self._peek_callable_name_before_paren()
            if callable_name is not None and (not spaced or callable_name in _FUNCTION_LIKE_NAMES):
                tags.add("callable_name")
            return frozenset(tags)
        if self._segmenter.starts_assignment_at(self.pos):
            tags.add("assignment_reference")
        if token.value in _MEASUREMENT_OPS:
            tags.add("measurement")
        kind, _, _ = self._segmenter.expression_head(self.pos)
        if kind == "text":
            tags.add("text_selection")
        if kind == "cell":
            tags.add("inside_outside_cell")
        if kind == "edge":
            tags.add("edge_binary_prefix")
        if kind == "rectangle":
            tags.add("rectangle_prefix")
        if token.value in _PREFIX_BOOLEAN_OPS:
            tags.add("prefix_boolean")
        if token.value in _UNARY_OPS:
            tags.add("unary_ident")
        callable_name, spaced = self._peek_callable_name_before_paren()
        if (
            callable_name is not None
            and callable_name not in _GENERIC_PREFIX_OPS
            and (not spaced or callable_name in _FUNCTION_LIKE_NAMES)
        ):
            tags.add("callable_name")
        spaced_operand = self._current_token_is_spaced_operand_before_paren()
        if spaced_operand and token.value != "STAMP":
            tags.add("spaced_operand_before_paren")
        if (
            not spaced_operand
            and self._peek().type == TT.SYMBOL
            and self._peek().value == "("
            and token.value not in _GENERIC_PREFIX_OPS
        ):
            tags.add("plain_function_call")
        if token.value in _GENERIC_PREFIX_OPS:
            tags.add("generic_prefix_op")
        return frozenset(tags)

    def _resolve_prefix_expression_schema(self, token):
        return PREFIX_EXPRESSION_SCHEMA_REGISTRY.match(self._collect_prefix_expression_tags(token))

    def _parse_ident_nud(self, token, loc, stop_tokens, stop_on_newline):
        if self._peek().raw == "(" and self._active_statement_cst("property"):
            return self._parse_function_call()
        if self._expression_context == "layer" and token.value in extents.FIELDS:
            primary = extents.primary_at(self, self.pos)
            if primary is not None:
                return extents.parse(self, primary)
        if self._expression_context == "layer" and token.value in directional_sizing.FIELDS:
            primary = directional_sizing.primary_at(self, self.pos)
            if primary is not None:
                return directional_sizing.parse(self, primary)
        if self._expression_context == "layer" and token.value in push.FIELDS:
            primary = push.primary_at(self, self.pos)
            if primary is not None:
                return push.parse(self, primary)
        if self._expression_context not in {"modifier", "dfm"} and token.value in OP_STARTS:
            hit = match_tokens(self.tokens, self.pos)
            if (hit and hit[0].route == "operation" and not self._segmenter.starts_assignment_at(self.pos)
                    and not (self._peek().type == TT.SYMBOL and self._peek().value in {":", "::"})):
                return self._parse_generic_operation()
        if token.value in {"CMACRO", "FMACRO"} and self._macro_callee_at(self.pos+1) is not None:
            return self._parse_macro_invocation(inline=True)
        if token.value in {"INTERNAL", "EXTERNAL", "ENCLOSURE", "INTERACT"} and not self._can_start_expression_token(self._peek()):
            if (token.value != "INTERACT" and self._peek().type == TT.NEWLINE
                    and self._expression_context not in {"modifier", "dfm", "scalar"}):
                i = self._next_non_newline_index(self.pos + 1)
                if self._can_start_expression_token(self.tokens[i]) and not self._field_starts_statement(i):
                    return self._parse_generic_operation()
            return self._parse_ident_layer_ref(token, loc, stop_tokens, stop_on_newline)
        if self._expression_context == "modifier":
            name, _ = self._peek_callable_name_before_paren()
            if name is not None:
                return self._parse_function_call()
            return self._parse_ident_layer_ref(token, loc, stop_tokens, stop_on_newline)
        if ((token.value in {"CUT", "TOUCH"} and self._expression_context != "dfm")
                or (token.value in {"INSIDE", "OUTSIDE"} and self._expression_context == "layer"
                    and self._segmenter.expression_head(self.pos)[0] is None and self._peek().value != "OF")):
            # These words are also infix operators and can be bare layer names.
            i = self._next_non_newline_index(self.pos + 1)
            nxt = self.tokens[i]
            if (self._segmenter.expression_head(self.pos)[0] != "edge"
                    and self._can_start_expression_token(nxt) and not (nxt.type == TT.IDENT and nxt.value in _INFIX_BP)
                    and not self._segmenter.starts_assignment_at(i)
                    and (i == self.pos + 1 or not self._segmenter.starts_line_statement_at(i))):
                return self._parse_generic_operation()
        if token.value in {"NOT", "NET"} and self._expression_context != "dfm" and not self._segmenter.starts_assignment_at(self.pos):
            kind, _, _ = self._segmenter.expression_head(self.pos)
            if kind == "net_names" and not (self._peek().type == TT.SYMBOL and self._peek().value in {":", "::"}):
                return self._parse_net_names(None, loc, stop_tokens, stop_on_newline)
            if kind in {"negative", "with"}:
                return self._parse_compound_binary_prefix()
        schema = self._resolve_prefix_expression_schema(token)
        handler = getattr(self, schema.parser_method)
        return handler(token, loc, stop_tokens, stop_on_newline)

    def _parse_ident_layer_ref(self, token, loc, stop_tokens, stop_on_newline):
        del token, stop_tokens, stop_on_newline
        return ast.LayerRef(name=self._parse_name(), **loc)

    def _parse_ident_measurement_nud(self, token, loc, stop_tokens, stop_on_newline):
        del token, loc, stop_tokens, stop_on_newline
        return self._parse_measurement_operation()

    def _parse_inside_outside_cell_nud(self, token, loc, stop_tokens, stop_on_newline):
        del token
        words = self._consume_expression_head()
        return self._parse_cell_selection(" ".join(words), None, loc, stop_tokens, stop_on_newline)

    def _parse_prefix_edge_binary_nud(self, token, loc, stop_tokens, stop_on_newline):
        del token, loc, stop_tokens, stop_on_newline
        return self._parse_compound_binary_prefix()

    def _parse_rectangle_nud(self, token, loc, stop_tokens, stop_on_newline):
        return rectangles.rectangle(self, " ".join(self._consume_expression_head()), loc)

    def _parse_prefix_boolean_nud(self, token, loc, stop_tokens, stop_on_newline):
        if token.value == "AND" and self._expression_context == "layer":
            return parse_and(self, None, self.pos, stop_tokens, stop_on_newline)
        return self._parse_prefix_boolean()

    def _parse_ident_unary_nud(self, token, loc, stop_tokens, stop_on_newline):
        return self._parse_unary_ident_nud(token, loc, stop_tokens, stop_on_newline)

    def _parse_function_call_nud(self, token, loc, stop_tokens, stop_on_newline):
        del token, loc, stop_tokens, stop_on_newline
        return self._parse_function_call()

    def _parse_generic_operation_nud(self, token, loc, stop_tokens, stop_on_newline):
        del token, loc, stop_tokens, stop_on_newline
        return self._parse_generic_operation()

    def _collect_led_expression_tags(self, token):
        tags = set()
        if token.type == TT.SYMBOL:
            if token.value == "?":
                tags.add("ternary_question")
            elif token.value == "=":
                tags.add("equals_symbol")
            elif token.value in _COMPARISON_SYMBOLS:
                tags.add("comparison_symbol")
            elif token.value in _ARITHMETIC_BP:
                tags.add("arithmetic_symbol")
            return frozenset(tags)

        if token.type != TT.IDENT:
            return frozenset(tags)

        kind, words, end = self._segmenter.expression_head(self.pos)
        if kind == "net" and self._expression_context not in {"modifier", "dfm"}:
            tags.add("net_interact")
        if kind == "net_names" and self._expression_context not in {"modifier", "dfm"} and not self._segmenter.starts_line_statement_at(self.pos):
            tags.add("net_names")
        if kind == "text":
            tags.add("text_selection")
        if kind == "cell":
            tags.add("inside_outside_cell")
        if token.value in _MEASUREMENT_OPS:
            tags.add("measurement")
        if token.value == "SIZE":
            tags.add("size")
        if token.value in {"HOLES", "DONUT"}:
            tags.add("holes_or_donut")
        if ((token.value == "RECTANGLE" and rectangles.postfix(self, self.pos+1))
                or kind == "rectangle" and ("ENCLOSE" in words or rectangles.postfix(self, end))):
            tags.add("rectangle")
        if kind == "edge":
            tags.add("edge_binary")
        if token.value == "WITH":
            tags.add("with")
        if kind == "geometry":
            tags.add("expand_or_convex_edge")
        if kind == "negative":
            tags.add("not_compound")
        if token.value in _INFIX_BP:
            tags.add("generic_ident")
        return frozenset(tags)

    def _resolve_led_expression_schema(self):
        return LED_EXPRESSION_SCHEMA_REGISTRY.match(self._collect_led_expression_tags(self._cur()))

    def _binding_power_for_led_schema(self, schema, token):
        if schema is None:
            return 0
        if schema.binding_power_source == "static":
            return schema.binding_power or 0
        if schema.binding_power_source == "arithmetic_symbol":
            if token.value == "^" and self._expression_context == "dfm":
                return 45
            return _ARITHMETIC_BP.get(token.value, 0)
        if schema.binding_power_source == "infix_ident":
            return _INFIX_BP.get(token.value, 0)
        if schema.binding_power_source == "edge_binary":
            return _INFIX_BP.get(token.value, 0)
        return 0

    def _led_binding_power(self):
        token = self._cur()
        if self._expression_context == "dfm_property":
            if token.type != TT.SYMBOL:
                return 0
            if token.value == "^":
                return 45
            return 5 if token.value in _COMPARISON_SYMBOLS else 1 if token.value == "?" else _ARITHMETIC_BP.get(token.value, 0)
        return self._binding_power_for_led_schema(self._resolve_led_expression_schema(), token)

    def _led(self, left, lbp, stop_tokens, stop_on_newline):
        token = self._cur()
        loc = self._loc(token)
        if self._expression_context == "dfm_property" and token.value in _COMPARISON_SYMBOLS:
            return self._parse_symbol_binary_led(left, lbp, loc, stop_tokens, stop_on_newline)
        if self._at_ident("NOT") and self._segmenter.expression_head(self.pos)[0] == "with":
            return self._parse_with_led(left, loc, stop_tokens, stop_on_newline)
        schema = self._resolve_led_expression_schema()
        handler = getattr(self, schema.parser_method)
        return handler(left, lbp, loc, stop_tokens, stop_on_newline)
