"""Hand-written recursive-descent parser for core SVRF constructs."""

from __future__ import annotations

import copy
import re
from types import GeneratorType

from . import ast, directional_grid
from .expression_parser import ExpressionParserMixin
from .operation_sites import index as operation_sites
from .exceptions import LexerError, NestingLimitError, ParseError, SVRFParseError
from .keywords import _DIRECTIVE_HEADS
from .lexer import Lexer
from .modifiers import QuotedScalar
from .operation_handlers import OperationParserMixin
from .parser_cursor import ParserCursorMixin
from .parser_steps import run_steps
from .preprocessor_schema import (
    CONDITIONAL_OPENERS, ELSE_BOUNDARY, PREPROCESSOR_SCHEMA_REGISTRY, THEN_BOUNDARY, pragma_arguments,
)
from . import protected_payload
from .segmenter import SegmenterConfig, StatementSegmenter
from .statement_handlers import StatementParserMixin
from .svrf_spec import PARSER_SPEC
from .tokens import LiteralBreak, Token, TokenType, rebase_tokens
from .tvf import tvf_prefix

TT = TokenType

_MEASUREMENT_OPS = PARSER_SPEC.table("measurement_ops")
_UNARY_OPS = PARSER_SPEC.table("unary_ops")
_PREFIX_BOOLEAN_OPS = PARSER_SPEC.table("prefix_boolean_ops")
_GENERIC_PREFIX_OPS = PARSER_SPEC.table("generic_prefix_ops")
_COMPARISON_SYMBOLS = PARSER_SPEC.table("comparison_symbols")
_ARITHMETIC_BP = PARSER_SPEC.table("arithmetic_bp")
_INFIX_BP = PARSER_SPEC.table("infix_bp")
_WITH_SECONDARY_OPS = PARSER_SPEC.table("with_secondary_ops")
_DIRECTIVE_SECONDARY_WORDS = PARSER_SPEC.table("directive_secondary_words")
_SIMPLE_KEYWORD_DIRECTIVES = PARSER_SPEC.table("simple_keyword_directives")
_DIRECTIVE_SAME_LINE_HEADS = PARSER_SPEC.table("directive_same_line_heads")
_TOP_LEVEL_EXPLICIT_HEADS = PARSER_SPEC.table("top_level_explicit_heads")
_MODIFIER_STARTERS = PARSER_SPEC.table("modifier_starters")
_DFM_PROPERTY_MODIFIERS = PARSER_SPEC.table("dfm_property_modifiers")
_RET_OPTION_STARTERS = PARSER_SPEC.table("ret_option_starters") | frozenset({"EMULATION"})
_EDGE_BINARY_PREFIX_OPS = PARSER_SPEC.table("edge_binary_prefix_ops")
_RULE_BODY_SAME_LINE_STARTERS = PARSER_SPEC.table("rule_body_same_line_starters") | frozenset(
    {"CMACRO", "FMACRO"}
)
_NOT_COMPOUND_OPS = PARSER_SPEC.table("not_compound_ops")
_WITH_TEXT_TRAILING_MODIFIERS = PARSER_SPEC.table("with_text_trailing_modifiers")

_DOC_MATH_FUNCTION_NAMES = PARSER_SPEC.family("doc_math_function_names")
_DOC_DFM_COORDINATE_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_coordinate_function_names")
_DOC_DFM_MEASUREMENT_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_measurement_function_names")
_DOC_DFM_COMPARISON_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_comparison_function_names")
_DOC_DFM_PER_SHAPE_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_per_shape_function_names")
_DOC_DFM_PROPERTY_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_property_function_names")
_DOC_DFM_NET_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_net_function_names")
_DOC_DFM_VECTOR_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_vector_function_names")
_DOC_DFM_MISC_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_misc_function_names")
_DOC_STRING_FUNCTION_NAMES = PARSER_SPEC.family("doc_string_function_names")
_DOC_DFM_FUNCTION_NAMES = PARSER_SPEC.family("doc_dfm_function_names")
_DOC_DEVICE_PROPERTY_FUNCTION_NAMES = PARSER_SPEC.family("doc_device_property_function_names")
_DOC_TRACE_PROPERTY_FUNCTION_NAMES = PARSER_SPEC.family("doc_trace_property_function_names")
_DOC_EFFECTIVE_PROPERTY_FUNCTION_NAMES = PARSER_SPEC.family("doc_effective_property_function_names")
_DOC_LVS_PROPERTY_INITIALIZE_FUNCTION_NAMES = PARSER_SPEC.family("doc_lvs_property_initialize_function_names")
_DOC_DEVICE_ANNOTATION_FUNCTION_NAMES = PARSER_SPEC.family("doc_device_annotation_function_names")
_DOC_HISTORICAL_ENCLOSURE_FUNCTION_NAMES = PARSER_SPEC.family("doc_historical_enclosure_function_names")
_DOC_BUILTIN_LANGUAGE_FUNCTION_NAMES = PARSER_SPEC.family("doc_builtin_language_function_names")
_DOC_ALL_FUNCTION_NAMES = PARSER_SPEC.family("doc_all_function_names")
_FUNCTION_LIKE_NAMES = PARSER_SPEC.table("function_like_names")
_DECLARATION_LINE = re.compile(r"(?:^|(?<=\r))[ \t]*(?:LAYER|DMACRO|VARIABLE)[ \t]+", re.I | re.M | re.ASCII)

_PREFIX_OPS = frozenset(
    _GENERIC_PREFIX_OPS | _UNARY_OPS | _PREFIX_BOOLEAN_OPS | _MEASUREMENT_OPS | _EDGE_BINARY_PREFIX_OPS
)
_EXPRESSION_PREFIX_WORDS = _PREFIX_OPS | {"WITH", "NOT"}
_SEGMENTER_CONFIG = SegmenterConfig(
    directive_heads=frozenset(_DIRECTIVE_HEADS),
    directive_same_line_heads=_DIRECTIVE_SAME_LINE_HEADS,
    directive_secondary_words=_DIRECTIVE_SECONDARY_WORDS,
    top_level_line_heads=frozenset(_TOP_LEVEL_EXPLICIT_HEADS | {"TRACE", "IF", "POLYGON", "RDB", "TVF"}),
    top_level_same_line_heads=frozenset(_TOP_LEVEL_EXPLICIT_HEADS | {"POLYGON", "RDB", "TVF"}),
    expression_like_directive_heads=_PREFIX_OPS,
    rule_body_same_line_starters=_RULE_BODY_SAME_LINE_STARTERS,
    comparison_symbols=_COMPARISON_SYMBOLS,
    arithmetic_symbols=frozenset(_ARITHMETIC_BP),
    expression_operator_words=frozenset(_INFIX_BP) | _PREFIX_OPS | {"WITH"},
    infix_words=frozenset(_INFIX_BP) - {"BY"},
    expression_prefix_words=_EXPRESSION_PREFIX_WORDS,
    modifier_starters=_MODIFIER_STARTERS,
    prefix_boolean_ops=_PREFIX_BOOLEAN_OPS,
    group_continuation_keywords=_EXPRESSION_PREFIX_WORDS,
    measurement_ops=_MEASUREMENT_OPS,
)


def _copy_statement_body(body):
    # Seed deepcopy from the leaves up so shared headers can own independent deep trees.
    memo = {}
    for root in body:
        for node in reversed(list(root.walk())):
            copy.deepcopy(node, memo)
    return copy.deepcopy(body, memo)


class Parser(ParserCursorMixin, StatementParserMixin, OperationParserMixin, ExpressionParserMixin):
    """Parse a token stream into an SVRF AST."""

    def __init__(self, tokens, filename="<input>", source_text="", strict=False):
        self.tokens = tokens
        self.filename = filename
        self.source_text = source_text or ""
        self.strict = strict
        self.pos = 0
        self.length = len(tokens)
        self.warnings = []
        self._current_statement_cst = None
        self._expression_context = "scalar"
        self._expression_start = 0
        self._ternary_separator = None
        self._macro_signatures = {}
        self._neighbors, self._selections = operation_sites(tokens)
        self._segmenter = StatementSegmenter(tokens, _SEGMENTER_CONFIG, source_text)

    def parse(self):
        start = self.pos
        statements = [self._parse_tvf_script()] if self._at(TT.TVF_SCRIPT) else self._parse_sequence(mode="top")
        line = statements[0].line if statements else 1
        col = statements[0].col if statements else 1
        program = ast.Program(statements=statements, line=line, col=col)
        return self._finish_node(program, start)

    def _parse_tvf_script(self):
        from .source_map import SourceFile
        from .tvf import TvfLiterals, opaque_tcl_message

        script = self._advance()
        text = script.raw
        source = SourceFile(self.filename, text)
        tokens = []
        ranges = []
        tail = None
        end = len(text)
        for kind, start, stop in tvf_prefix(text):
            if kind != "literal":
                end = start
                line, col = source.position(start)
                tail = Token(TT.INVALID, text[start], line, col, line, col + 1, start, start + 1)
                break
            ranges.append((start, stop))

        if ranges:
            tvf = TvfLiterals(text, ranges)
            try:
                part = Lexer(tvf.text, self.filename, _svrf_only=True).tokens()
            except LexerError as exc:
                logical = SourceFile(self.filename, tvf.text)
                offset = logical.line_starts[exc.line - 1] + exc.col - 1
                line, col = source.position(tvf.physical(offset))
                raise LexerError(exc.message, line, col, width=exc.width) from exc
            if len(ranges) == 1:
                start = ranges[0][0]
                rebase_tokens(part, *source.position(start), start)
                tokens = part
            else:
                tokens = tvf.map_tokens(part, source)
            tokens[-1] = LiteralBreak(tokens[-1])
        status = "literal" if tail is None else ("partial" if tokens else "opaque")
        line, col = source.position(end)
        tokens.append(Token(TT.EOF, "", line, col, offset=end, end_offset=end))
        inner = type(self)(tokens, self.filename, text, self.strict)
        body = inner.parse().statements
        self.warnings.extend(inner.warnings)
        wrapper = ast.TvfScript(content=text, body=body, parse_status=status, **self._loc(script))
        if tail is not None:
            # The syntax warning marks one character; the entire suffix is unvalidated.
            wrapper._tail_site = ast.AstNode(
                line=tail.line, col=tail.col, end_line=script.end_line, end_col=script.end_col,
                start_offset=end, end_offset=script.end_offset, filename=self.filename,
                source_text=ast._span_text(text, end, len(text)),
            )
            if kind == "unterminated":
                self._warn("parser.tvf.unterminated_verbatim", "Unterminated braced tvf::VERBATIM argument", token=tail)
            else:
                self._warn("parser.tvf.opaque_tcl", opaque_tcl_message(text, end), token=tail)
        return wrapper

    def _starts_line_statement_at(self, idx):
        return self._segmenter.starts_line_statement_at(idx)

    def _next_non_newline_token(self, idx):
        return self._segmenter.next_non_newline_token(idx)

    def _starts_same_line_statement_at(self, idx, mode):
        return self._segmenter.starts_same_line_statement_at(idx, mode)

    def _at_directive_boundary(self):
        return self._segmenter.at_directive_boundary(self.pos)

    def _starts_property_alternative(self, idx):
        # A conditional assignment belongs to the shared program. Only
        # another header-only arm extends the list of alternative headers.
        while (self.tokens[idx].type == TT.PREPROCESSOR
               and (self.tokens[idx].value in CONDITIONAL_OPENERS or self.tokens[idx].value == "#ELSE")):
            while self.tokens[idx].type not in (TT.NEWLINE, TT.EOF):
                idx += 1
            idx = self._next_non_newline_index(idx)
        header = self._segmenter.scan_property_block_header(idx, stop_preprocessors={"#ELSE", "#ENDIF"})
        return (header is not None and self.tokens[header.body_start].type == TT.PREPROCESSOR
                and self.tokens[header.body_start].value in {"#ELSE", "#ENDIF"})

    def _complete_property_headers(self, headers):
        body = self._parse_property_block_body()
        self._close_property_block()
        for i, block in enumerate(headers):
            block.body = _copy_statement_body(body) if i else body

    def _parse_sequence(self, mode, stop_symbols=None, stop_preprocessors=None):
        statements, _ = run_steps(self._sequence_steps(mode, stop_symbols, stop_preprocessors))
        return statements

    def _sequence_steps(self, mode, stop_symbols=None, stop_preprocessors=None, enclosing_headers=None):
        """Yield branch work; return the statements and their effect on a pending DFM spec."""
        statements = []
        stop_symbols = stop_symbols or set()
        stop_preprocessors = stop_preprocessors or set()
        pending_property_headers = []
        pending_dfm_spec = False
        dfm_effect = None

        while True:
            next_idx = self._segmenter.next_non_newline_index(self.pos)
            self.pos = next_idx
            token = self._cur()
            if token.type == TT.EOF:
                break
            if token.type == TT.PREPROCESSOR and token.value in stop_preprocessors:
                break
            if token.type == TT.SYMBOL and token.value in stop_symbols:
                break
            if mode in {"dfm_fill", "dfm_mat"} and not self._starts_dfm_fill_item(self.pos, mode):
                break
            if mode == "perc_load" and not self._starts_perc_load_item(self.pos):
                break

            statement_cst = self._segmenter.next_statement_cst(
                self.pos,
                mode,
                stop_symbols=stop_symbols,
                stop_preprocessors=stop_preprocessors,
            )
            if statement_cst is None:
                break
            start = statement_cst.start
            self.pos = start
            prev_statement_cst = self._current_statement_cst
            self._current_statement_cst = statement_cst
            try:
                if mode not in {"dfm_fill", "dfm_mat"} and pending_dfm_spec and self._starts_dfm_fill_item(self.pos):
                    if token.type == TT.PREPROCESSOR:
                        stmt = self._parse_preprocessor("dfm_fill")
                    elif token.type == TT.RULE_COMMENT:
                        stmt = self._parse_rule_comment_statement()
                    else:
                        stmt = self._parse_dfm_fill_clause()
                else:
                    stmt = self._parse_statement(mode)
                if isinstance(stmt, GeneratorType):
                    stmt, effect, headers = yield stmt
                    if headers:
                        pending_property_headers.extend(headers)
                        idx = self._next_non_newline_index()
                        following = self.tokens[idx]
                        if (enclosing_headers is not None and following.type == TT.PREPROCESSOR
                                and following.value in stop_preprocessors):
                            enclosing_headers.extend(pending_property_headers)
                            pending_property_headers.clear()
                        elif not (following.type == TT.PREPROCESSOR and following.value in CONDITIONAL_OPENERS
                                  and self._starts_property_alternative(idx)):
                            self._complete_property_headers(pending_property_headers)
                            pending_property_headers.clear()
                else:
                    effect = self._dfm_spec_effect(stmt)
            except ParseError as exc:
                if isinstance(exc, NestingLimitError):
                    raise
                opening = None
                if exc.recovery_end is None and exc.recovery_limit is None:
                    opening = self._segmenter.unclosed_group(statement_cst)
                if opening is not None:
                    # A grouped operand may already have read into the next line.
                    self.pos = min(self.pos, statement_cst.end)
                    site = opening
                    if (self.pos == statement_cst.end and statement_cst.head is not None
                            and statement_cst.head.words == ("VARIABLE",)):
                        site = self._cur()
                    if site is not exc.token:
                        exc = ParseError("Expected ) to close expression", site.line, site.col, site)
                    if self.strict:
                        raise exc from None
                elif self.strict:
                    raise
                if exc.recovery_end is not None:
                    statement_cst = self._segmenter.recovery_span(
                        statement_cst, exc.recovery_end, stop_symbols, stop_preprocessors, exc.recovery_limit,
                    )
                skipped = self._recover_after_error(
                    statement_cst,
                    stop_symbols,
                    stop_preprocessors,
                )
                diagnostic = self._warn(
                    "parser.parse_error",
                    f"{str(exc).split(': ', 1)[-1]} [{self._describe_statement_cst(statement_cst)}]",
                    token=exc.token,
                    line=exc.line,
                    col=exc.col,
                )
                stmt = ast.ErrorNode(
                    message=str(diagnostic),
                    skipped_text=skipped,
                    line=exc.line,
                    col=exc.col,
                )
                effect = False
            finally:
                self._current_statement_cst = prev_statement_cst
            if stmt is not None:
                operation = stmt.expression if isinstance(stmt, ast.LayerAssignment) else stmt
                if isinstance(operation, ast.DRCOp) and operation.op == "NET AREA RATIO":
                    self._attach_ratio_tail(operation)
                statements.append(self._finish_node(stmt, start))
                if effect is not None:
                    pending_dfm_spec = dfm_effect = effect
            if self.pos == start:
                self._warn(
                    "parser.stuck",
                    f"Parser stuck at {token.raw!r} in {self._describe_statement_cst(statement_cst)}, force advancing",
                    token=token,
                )
                if statement_cst.end > start:
                    self.pos = statement_cst.end
                else:
                    self._advance()

        return statements, dfm_effect

    def _statement_cst_at_current(self, mode=None):
        statement_cst = self._current_statement_cst
        if statement_cst is None:
            return None
        if mode is not None and statement_cst.mode != mode:
            return None
        if statement_cst.start != self.pos:
            return None
        return statement_cst

    def _active_statement_cst(self, mode=None):
        statement_cst = self._current_statement_cst
        if statement_cst is None:
            return None
        if mode is not None and statement_cst.mode != mode:
            return None
        return statement_cst

    def _at_active_statement_end(self, mode=None):
        statement_cst = self._active_statement_cst(mode)
        if statement_cst is None:
            return False
        return self.pos >= statement_cst.end

    def _at_statement_limit(self, mode, allow_same_line_statement=False, use_active_unit=True):
        if use_active_unit and self._at_active_statement_end(mode):
            return True
        return self._at_statement_boundary(
            mode,
            allow_same_line_statement=allow_same_line_statement,
        )

    def _describe_statement_cst(self, statement_cst):
        if statement_cst is None:
            return "statement"
        head = statement_cst.parse_kind
        if statement_cst.head_kind != statement_cst.parse_kind:
            head = f"{head}/{statement_cst.head_kind}"
        if statement_cst.head_value is not None:
            head = f"{head}:{statement_cst.head_value}"
        boundary = statement_cst.boundary_kind
        if statement_cst.boundary_value is not None:
            boundary = f"{boundary}:{statement_cst.boundary_value}"
        return f"{head} -> {boundary}"

    def _at_statement_boundary(self, mode, allow_same_line_statement=False):
        return self._segmenter.at_statement_boundary(
            self.pos,
            mode,
            allow_same_line_statement=allow_same_line_statement,
        )

    def _recover_after_error(self, statement_cst, stop_symbols, stop_preprocessors):
        parts = [
            str(self.tokens[idx].raw)
            for idx in range(statement_cst.start, statement_cst.end)
        ]
        target_end = statement_cst.end
        while self.pos < target_end:
            self._advance()
        if statement_cst.end > statement_cst.start:
            return " ".join(parts).strip()
        if not parts:
            while True:
                token = self._cur()
                if token.type == TT.EOF:
                    break
                if token.type == TT.NEWLINE:
                    self._advance()
                    break
                if token.type == TT.PREPROCESSOR and token.value in stop_preprocessors:
                    break
                if token.type == TT.SYMBOL and token.value in stop_symbols:
                    break
                parts.append(str(token.raw))
                self._advance()
        return " ".join(parts).strip()

    def _can_start_expression_token(self, token=None):
        token = self._cur() if token is None else token
        if token.type in (TT.IDENT, TT.NUMBER, TT.STRING):
            return True
        return token.type == TT.SYMBOL and token.value in {"(", "[", "-", "+", "!", "~", "$"}

    def _consume_expression_head(self):
        kind, words, end = self._segmenter.expression_head(self.pos)
        if kind is None:
            return (self._advance().value,)
        self.pos = end
        return words

    def _consume_operation_continuation_newlines(self):
        consumed = False
        while self._cur().type == TT.NEWLINE and self._segmenter.continues_operation_across_newline(self.pos):
            self._advance()
            consumed = True
        return consumed

    def _consume_expression_continuation_newlines(self):
        consumed = False
        while self._cur().type == TT.NEWLINE and self._segmenter.continues_across_newline(self.pos):
            self._advance()
            consumed = True
        return consumed

    def _consume_rhs_newlines(self):
        consumed = False
        while self._cur().type == TT.NEWLINE and self._segmenter.continues_rhs_across_newline(self.pos):
            self._advance()
            consumed = True
        return consumed

    def _current_token_is_spaced_operand_before_paren(self):
        token = self._cur()
        nxt = self._peek()
        if token.type != TT.IDENT or nxt.type != TT.SYMBOL or nxt.value != "(":
            return False
        if nxt.line != token.end_line or nxt.col == token.end_col:
            return False
        return token.value not in (
            _FUNCTION_LIKE_NAMES
            | _GENERIC_PREFIX_OPS
            | _PREFIX_BOOLEAN_OPS
            | _UNARY_OPS
            | _MEASUREMENT_OPS
            | _EDGE_BINARY_PREFIX_OPS
            | {"WITH", "NOT"}
        )

    def _peek_callable_name_before_paren(self):
        save = self.pos
        try:
            name = self._parse_name()
        except ParseError:
            self.pos = save
            return None, False
        last_token = self.tokens[self.pos - 1] if self.pos > save else None
        nxt = self._cur()
        self.pos = save
        if last_token is None or nxt.type != TT.SYMBOL or nxt.value != "(":
            return None, False
        spaced = nxt.line != last_token.end_line or nxt.col != last_token.end_col
        return name, spaced

    def _parse_prefix_operand(self):
        token = self._cur()
        loc = self._loc(token)
        if self._current_token_is_spaced_operand_before_paren():
            self._advance()
            return ast.LayerRef(name=token.value, **loc)
        return self._parse_expression(50)

    def _parse_layer(self):
        return self._parse_statement_shape("layer")

    def _parse_variable(self):
        return self._parse_statement_shape("variable")

    def _parse_include(self, embedded=False, *, preprocessor=False):
        from .include_syntax import parse_path

        if preprocessor:
            start = self._expect(TT.PREPROCESSOR, "#INCLUDE")
        else:
            start = self._expect(TT.IDENT, "INCLUDE")
        path = parse_path(self)
        if preprocessor:
            self._match(TT.NEWLINE)
        return ast.Include(path=path, embedded=embedded, preprocessor=preprocessor, **self._loc(start))

    def _parse_group(self):
        return self._parse_statement_shape("group")

    def _parse_simple_keyword_directive(self):
        return self._parse_statement_shape("simple_keyword_directive")

    def _parse_device(self):
        return self._parse_statement_shape("device")

    def _parse_dmacro(self):
        return self._parse_statement_shape("dmacro")

    def _parse_macro_call(self):
        return self._parse_statement_shape("macro_call")

    def _parse_attach(self):
        return self._parse_statement_shape("attach")

    def _parse_trace_property(self):
        return self._parse_statement_shape("trace_property")

    def _parse_directive(self):
        return self._parse_statement_shape("directive")

    def _parse_directive_head(self):
        start, keywords = self._consume_head_from_statement_cst()
        if keywords is not None:
            return start, keywords
        start = self._expect(TT.IDENT)
        keywords = [start.value]
        while (self._cur().type == TT.IDENT and self._cur().value in _DIRECTIVE_SECONDARY_WORDS
               and self._peek().raw not in {":", "::"}):
            keywords.append(self._advance().value)
        return start, keywords

    def _parse_directive_arguments(self):
        arguments = []
        while True:
            if self._cur().type == TT.NEWLINE:
                if self._consume_directive_continuation_newline():
                    continue
                break
            if self._at_directive_boundary():
                break
            if self._at_symbol("["):
                arguments.append(self._parse_bracketed_scalar_sequence(verbatim=True))
            else:
                arguments.append(self._parse_scalar_argument())
        return arguments

    def _consume_directive_continuation_newline(self):
        if self._cur().type != TT.NEWLINE:
            return False
        if not self._segmenter.continues_directive_across_newline(self.pos):
            return False
        self.pos = self._next_non_newline_index()
        return True

    def _parse_assignment(self):
        start = self._cur()
        name = self._parse_name()
        self._skip_newlines()
        self._expect(TT.SYMBOL, "=")
        self._consume_rhs_newlines()
        if self._at_statement_boundary("top", allow_same_line_statement=False):
            self._warn(
                "parser.assignment.empty",
                f"Empty assignment for {name}",
                token=start,
            )
            return ast.LayerAssignment(name=name, expression=None, **self._loc(start))
        expression = self._parse_expression(stop_on_newline=True, context="scalar" if self._active_statement_cst("property") else "layer")
        return ast.LayerAssignment(name=name, expression=expression, **self._loc(start))

    def _parse_rule_check(self):
        return self._parse_statement_shape("rule_check")

    def _parse_rule_check_header(self):
        statement_cst = self._statement_cst_at_current("top")
        if statement_cst is None or statement_cst.rule_check_header is None:
            token = self._cur()
            raise ParseError(
                "Missing rule-check CST header metadata",
                token.line,
                token.col,
                token,
            )
        start = self._cur()
        self.pos = statement_cst.rule_check_header.body_start
        return start, statement_cst.rule_check_header.name

    def _parse_rule_check_comments(self):
        comments = []
        while self._cur().type == TT.RULE_COMMENT:
            comments.append(self._parse_rule_comment())
            self._skip_newlines()
        return comments

    def _parse_rule_check_body(self):
        return self._parse_sequence(mode="rule", stop_symbols={"}"})

    def _parse_rule_comment(self):
        token = self._expect(TT.RULE_COMMENT)
        return self._split_comment_segments(token.value, self._loc(token))

    @staticmethod
    def _split_comment_segments(text, loc):
        segments = []
        last = 0
        for match in re.finditer(r"\\(\^)|(\^)([A-Za-z_][A-Za-z0-9_]*)", text):
            if match.group(1):
                if match.start() > last:
                    segments.append(text[last:match.start()])
                segments.append("^")
                last = match.end()
                continue
            if match.start() > last:
                segments.append(text[last:match.start()])
            segments.append(ast.VarRef(name=match.group(3), **loc))
            last = match.end()
        if last < len(text):
            segments.append(text[last:])

        merged = []
        for seg in segments:
            if isinstance(seg, str) and merged and isinstance(merged[-1], str):
                merged[-1] += seg
            else:
                merged.append(seg)
        return merged or [""]

    def _parse_preprocessor(self, mode):
        schema = PREPROCESSOR_SCHEMA_REGISTRY.match(self._cur().value)
        handler = getattr(self, schema.parser_method)
        return handler(mode) if schema.name in {"conditional", "encrypted_block"} else handler()

    def _parse_define(self):
        start = self._expect(TT.PREPROCESSOR, "#DEFINE")
        env = self._match(TT.SYMBOL, "$")
        name = self._parse_name(allow_missing=True, preserve_case=bool(env))
        if env:
            name = "$" + (name or "")
        value = self._collect_line_text(literal=True) or None
        return ast.Define(name=name or "", value=value, **self._loc(start))

    def _parse_undefine(self):
        start = self._expect(TT.PREPROCESSOR, "#UNDEFINE")
        env = self._match(TT.SYMBOL, "$")
        name = self._parse_name(allow_missing=True, preserve_case=bool(env))
        if env:
            name = "$" + (name or "")
        args = ([name] if name is not None else []) + self._collect_line_arguments()
        return ast.Directive(keywords=["#UNDEFINE"], arguments=args, **self._loc(start))

    def _parse_pp_include(self):
        return self._parse_include(preprocessor=True)

    def _parse_preprocessor_directive(self):
        begin = self.pos
        start = self._expect(TT.PREPROCESSOR)
        # A matching closer is consumed by its enclosing production, never here.
        if PREPROCESSOR_SCHEMA_REGISTRY.match(start.value).name == "terminator":
            message = "Unexpected preprocessor terminator"
            self._warn("parser.preprocessor.unexpected_terminator", message, token=start)
            while self._cur().type not in (TT.NEWLINE, TT.EOF):
                self._advance()
            return ast.ErrorNode(message=message, skipped_text=self._verbatim_tokens(begin, self.pos),
                                 **self._loc(start))
        self._warn("parser.preprocessor.unknown", "Unknown preprocessor directive", token=start)
        args = self._collect_line_arguments(unknown_directive=True)
        return ast.Directive(keywords=[start.value], arguments=args, **self._loc(start))

    def _parse_pp_option(self):
        start = self._advance()
        words = [start.value]
        if self._at(TT.IDENT):
            words.append(self._advance().value)
        begin = self.pos
        while self._cur().type not in (TT.NEWLINE, TT.EOF):
            self._advance()
        args = pragma_arguments(self.tokens[begin:self.pos])
        if start.value == "#USING":
            args = [word.upper() for word in args]
        self._match(TT.NEWLINE)
        return ast.Directive(keywords=words, arguments=args, **self._loc(start))

    def _ifdef_header(self):
        start = self._expect(TT.PREPROCESSOR)
        negated = start.value == "#IFNDEF"
        if self._match(TT.SYMBOL, "$"):
            token = self._cur()
            name = self._parse_name(preserve_case=True)
            if not name:
                raise ParseError("Expected a name", token.line, token.col, token)
            name = "$" + name
        else:
            name = self._parse_name(allow_missing=True)
        value = self._collect_line_text(literal=start.value != "#IFDEF_EXP") or None
        return start, name, value, negated

    def _parse_ifdef(self, mode):
        control, _, headers = run_steps(self._ifdef_steps(mode))
        if headers:
            self._complete_property_headers(headers)
        return control

    def _ifdef_steps(self, mode):
        start, name, value, negated = self._ifdef_header()

        stops = THEN_BOUNDARY
        headers = []
        then_effect = else_effect = None
        then_header, then_property = self._parse_ifdef_branch_header(mode, stops)
        then_body = []
        if then_header is None and then_property is None:
            then_body, then_effect = yield self._sequence_steps(mode, stop_preprocessors=stops, enclosing_headers=headers)

        else_body = []
        else_header = else_property = None
        if self._match(TT.PREPROCESSOR, "#ELSE"):
            self._collect_line_text()
            stops = ELSE_BOUNDARY
            else_header, else_property = self._parse_ifdef_branch_header(mode, stops)
            if else_header is None and else_property is None:
                else_body, else_effect = yield self._sequence_steps(mode, stop_preprocessors=stops, enclosing_headers=headers)

        self._expect(TT.PREPROCESSOR, "#ENDIF", "Expected #ENDIF to close conditional")
        self._collect_line_text()

        if then_header is not None or else_header is not None:
            then_body, else_body = self._finalize_ifdef_rule_bodies(then_header, else_header)
            # A present arm now holds a block, not a DFM spec; an absent arm preserves the input.
            then_effect = False if then_body else None
            else_effect = False if else_body else None
        if then_property is not None:
            then_body.append(then_property)
            headers.append(then_property)
            then_effect = False
        if else_property is not None:
            else_body.append(else_property)
            headers.append(else_property)
            else_effect = False
        if mode == "top" and self._perc_select_header(then_body) and self._perc_select_header(else_body):
            # Both alternatives end at SELECT [PARALLEL]. The following list
            # belongs to both loads, with the same source sites but independent nodes.
            selections, _ = yield self._sequence_steps("perc_load", stop_preprocessors={"#ELSE", "#ENDIF"})
            then_body[0].body.extend(selections)
            else_body[0].body.extend(_copy_statement_body(selections))
        conditional = ast.IfDefExp if start.value == "#IFDEF_EXP" else ast.IfDef
        control = conditional(
            name=name or "",
            value=value,
            negated=negated,
            then_body=then_body,
            else_body=else_body,
            **self._loc(start),
        )
        if mode in {"top", "macro", "rule"}:
            control = directional_grid.shared(self, control)
        return control, self._merge_dfm_effects(then_effect, else_effect), headers

    def _parse_ifdef_branch_header(self, mode, stop_preprocessors):
        if mode == "top":
            return self._try_parse_conditional_rule_header(stop_preprocessors), None
        if mode in ("macro", "property"):
            return None, self._try_parse_conditional_property_header(stop_preprocessors)
        return None, None

    def _finalize_ifdef_rule_bodies(self, then_header, else_header):
        shared_body = self._parse_sequence(mode="rule", stop_symbols={"}"})
        self._expect(TT.SYMBOL, "}")
        then_body = []
        else_body = []
        if then_header is not None:
            then_body = [self._build_conditional_rule_block(then_header, shared_body)]
        if else_header is not None:
            else_body = [self._build_conditional_rule_block(else_header, shared_body)]
        return then_body, else_body

    def _build_conditional_rule_block(self, header, shared_body):
        return ast.RuleCheckBlock(
            name=header["name"],
            comments=header["comments"],
            body=_copy_statement_body(header["body"]) + _copy_statement_body(shared_body),
            **header["loc"],
        )

    def _try_parse_conditional_rule_header(self, stop_preprocessors):
        save = self.pos
        self._skip_newlines()
        header = self._segmenter.scan_rule_check_header(self.pos)
        if header is None:
            self.pos = save
            return None

        start = self._cur()
        try:
            name = header.name
            self.pos = header.body_start

            comments = []
            while self._cur().type == TT.RULE_COMMENT:
                comments.append(self._parse_rule_comment())
                self._skip_newlines()

            body = self._parse_sequence(mode="rule", stop_symbols={"}"}, stop_preprocessors=stop_preprocessors)
            if self._cur().type == TT.PREPROCESSOR and self._cur().value in stop_preprocessors:
                return {
                    "name": name,
                    "comments": comments or None,
                    "body": body,
                    "loc": self._loc(start),
                }
        except ParseError:
            pass

        self.pos = save
        return None

    def _try_parse_conditional_property_header(self, stop_preprocessors):
        save = self.pos
        self._skip_newlines()
        header = self._segmenter.scan_property_block_header(
            self.pos,
            stop_preprocessors=stop_preprocessors,
        )
        if header is None:
            self.pos = save
            return None

        start = self.pos
        self.pos = header.body_start
        self._skip_newlines()
        if self._cur().type == TT.PREPROCESSOR and self._cur().value in stop_preprocessors:
            return self._finish_node(ast.PropertyBlock(properties=list(header.properties)), start)
        self.pos = save
        return None

    def _parse_encrypted_block(self, mode):
        start = self._expect(TT.PREPROCESSOR)
        self._match(TT.NEWLINE)
        content = ""
        content_token = None
        if self._at(TT.ENCRYPTED):
            content_token = self._advance()
            content = content_token.value
        else:
            parts = []
            while not self._at(TT.EOF):
                if self._at(TT.PREPROCESSOR, "#ENDCRYPT"):
                    break
                if self._at(TT.NEWLINE):
                    parts.append("\n")
                    self._advance()
                    continue
                parts.append(str(self._advance().raw))
                if self._cur().type not in (TT.NEWLINE, TT.EOF):
                    parts.append(" ")
            content = "".join(parts).strip()

        if not self._match(TT.PREPROCESSOR, "#ENDCRYPT"):
            self._warn("parser.encrypted.unterminated", "Expected #ENDCRYPT to close block", token=start)
        body, warnings = self._inspect_payload(content, self.filename, content_token, self.source_text,
                                               strict=self.strict, mode=mode, signatures=self._macro_signatures,
                                               outer_tokens=self.tokens)
        self.warnings.extend(warnings)
        parse_status = ("partial" if warnings else "plaintext") if body else "opaque"
        return ast.EncryptedBlock(
            content=content,
            body=body,
            parse_status=parse_status,
            directive=start.value,
            **self._loc(start),
        )

    @classmethod
    def parse_plaintext_payload(cls, content, filename):
        """Only confidently parsed payloads may supply external INCLUDE files."""
        statements, warnings = cls._inspect_payload(content, filename)
        return [] if warnings else statements

    @classmethod
    def _inspect_payload(cls, content, filename, origin=None, outer_text=None, *, strict=False, mode="top",
                         signatures=None, outer_tokens=None):
        if not content or not content.strip():
            return [], []
        try:
            recovered_lexing = False
            try:
                tokens = Lexer(content, filename=filename).tokens()
            except LexerError:
                if "{" not in content and not _DECLARATION_LINE.search(content):
                    return [], []
                tokens = Lexer(content, filename=filename, recover_invalid=True).tokens()
                recovered_lexing = True
            literals = getattr(outer_tokens, "literals", None)
            if origin is not None and literals is not None:
                tokens = literals.map_tokens(tokens, outer_tokens.source_file, literals.logical(origin.offset))
            elif origin is not None:
                rebase_tokens(tokens, origin.line, origin.col, origin.offset)
            text = outer_text if origin else content
            if (mode in {"rule", "macro"} and not recovered_lexing and
                    any(t.type == TT.IDENT and t.value in protected_payload.HEAD_WORDS for t in tokens)):
                scoped = cls(tokens, filename=filename, source_text=text)
                if signatures:
                    scoped._macro_signatures.update(signatures)
                scoped_body = scoped._parse_sequence(mode)
                if not scoped.warnings and scoped._at(TT.EOF):
                    flags = protected_payload.evidence(scoped_body)
                    if flags and not flags & protected_payload.UNKNOWN:
                        if signatures is not None:
                            signatures.update(scoped._macro_signatures)
                        return scoped_body, []
            parser = cls(tokens, filename=filename, source_text=text)
            if signatures:
                parser._macro_signatures.update(signatures)
            statements = parser.parse().statements
        except (LexerError, ParseError, ValueError, RecursionError):
            return [], []
        if parser.warnings or recovered_lexing:
            if not cls._has_plaintext_declaration(statements):
                return [], []
        elif (protected_payload.evidence(statements) & (protected_payload.DECK | protected_payload.UNKNOWN)
              != protected_payload.DECK):
            return [], []
        if recovered_lexing:
            spans = iter(sorted((d.start_offset, d.end_offset) for d in parser.warnings))
            span = next(spans, None)
            warned_line = None
            for token in tokens:
                if token.type != TT.INVALID or token.line == warned_line:
                    continue
                while span is not None and span[1] <= token.offset:
                    span = next(spans, None)
                if span is None or token.offset < span[0]:
                    parser._warn("parser.encrypted.invalid_token", "Invalid token in plaintext payload", token=token)
                    warned_line = token.line
            parser.warnings.sort(key=lambda d: d.start_offset)
        if strict and parser.warnings:
            diagnostic = parser.warnings[0]
            token = next((t for t in tokens if t.offset >= diagnostic.start_offset), tokens[-1])
            raise ParseError(diagnostic.message, diagnostic.line, diagnostic.col, token)
        if signatures is not None and not parser.warnings and not recovered_lexing:
            signatures.update(parser._macro_signatures)
        return statements, parser.warnings

    @staticmethod
    def _has_plaintext_declaration(statements):
        pending = list(statements)
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.RuleCheckBlock, ast.LayerDef, ast.VariableDef, ast.DMacro)):
                return True
            if isinstance(node, ast.LayerAssignment) and isinstance(node.expression, (ast.DRCOp, ast.UnaryOp, ast.BinaryOp)):
                return True
            if isinstance(node, ast.IfDef):
                pending.extend(node.then_body)
                pending.extend(node.else_body)
        return False

    def _parse_property_block(self):
        return self._parse_statement_shape("property_block")

    def _parse_property_block_header(self):
        statement_cst = self._statement_cst_at_current()
        if statement_cst is None or statement_cst.property_block_header is None:
            token = self._cur()
            raise ParseError(
                "Missing property-block CST header metadata",
                token.line,
                token.col,
                token,
            )
        start = self._cur()
        self.pos = statement_cst.property_block_header.body_start
        return start, list(statement_cst.property_block_header.properties)

    def _property_declaration_boundary(self):
        # Look only at outer statement lines. Payloads and strings are single tokens.
        depth = 0
        for i in range(self.pos, self.length):
            token = self.tokens[i]
            if token.type == TT.SYMBOL:
                if token.value in {"[", "{", "("}:
                    depth += 1
                elif token.value in {"]", "}", ")"}:
                    if not depth:
                        break
                    depth -= 1
            elif token.type == TT.PREPROCESSOR:
                if token.value in CONDITIONAL_OPENERS:
                    depth += 1
                elif token.value in {"#ELSE", "#ENDIF"}:
                    if not depth:
                        break
                    if token.value == "#ENDIF":
                        depth -= 1
            elif (not depth and token.type == TT.IDENT and token.value == "LAYER"
                  and (i == self.pos or self.tokens[i-1].type == TT.NEWLINE)):
                end = self._segmenter.scan_name_end(self._next_non_newline_index(i+1))
                if end is not None and self.tokens[end].type == TT.NUMBER:
                    return i
        return None

    def _parse_property_block_body(self):
        boundary = self._property_declaration_boundary()
        parser = self
        if boundary is not None:
            # Bound the damaged body before parsing, so later statements cannot
            # contribute diagnostics or be consumed by expression recovery.
            t = self.tokens[boundary]
            eof = Token(TT.EOF, "", t.line, t.col, offset=t.offset, end_offset=t.offset)
            parser = type(self)([*self.tokens[self.pos:boundary], eof], self.filename, self.source_text, self.strict)
            parser._macro_signatures = self._macro_signatures
        body = parser._parse_sequence(
            mode="property",
            stop_symbols={"]", "}"},
            stop_preprocessors={"#ELSE", "#ENDIF"},
        )
        if parser is not self:
            self.pos += parser.pos
            self.warnings.extend(parser.warnings)
        return body

    def _finish_property_block(self, start, properties, body):
        self._close_property_block()
        return ast.PropertyBlock(properties=properties, body=body, **self._loc(start))

    def _close_property_block(self):
        # Header-only conditional arms are handled by _try_parse_conditional_property_header.
        if not self._match(TT.SYMBOL, "]"):
            self._warn("parser.property.unterminated", "Expected ']' to close property block", token=self._cur())

    def _parse_if_expr(self, mode):
        start, keywords = self._consume_head_from_statement_cst(("IF",))
        if keywords is None:
            start = self._expect(TT.IDENT, "IF")
        condition = self._parse_if_expr_condition(mode)
        then_body = self._parse_if_expr_block(mode, "Expected '{' to start IF body")
        elseifs, else_body = self._parse_if_expr_tail(mode)

        return ast.IfExpr(
            condition=condition,
            then_body=then_body,
            elseifs=elseifs,
            else_body=else_body,
            **self._loc(start),
        )

    def _parse_if_expr_condition(self, mode):
        self._skip_newlines()
        if mode == "property" and not self._at_symbol("("):
            self._field_error("Expected '(' after property IF")
        if self._match(TT.SYMBOL, "("):
            condition = self._parse_expression(stop_tokens={")"}, stop_on_newline=False)
            self._expect(TT.SYMBOL, ")")
            return condition
        return self._parse_expression(stop_on_newline=True)

    def _parse_if_expr_block(self, mode, message):
        self._skip_newlines()
        if mode == "property" and not self._at_symbol("{"):
            start = self.pos
            if self._at_ident("IF"):
                branch = self._parse_if_expr(mode)
            elif self._segmenter.starts_assignment_at(start):
                branch = self._parse_assignment()
            else:
                self._field_error("Expected an assignment, IF or compound statement")
            return [self._finish_node(branch, start)]
        self._expect(TT.SYMBOL, "{", message)
        body = self._parse_sequence(mode=mode, stop_symbols={"}"})
        self._expect(TT.SYMBOL, "}")
        return body

    def _parse_if_expr_tail(self, mode):
        elseifs = []
        else_body = []
        self._skip_newlines()
        while self._match(TT.IDENT, "ELSE"):
            self._skip_newlines()
            if self._match(TT.IDENT, "IF"):
                elseifs.append(self._parse_else_if_expr_branch(mode))
                self._skip_newlines()
                continue
            else_body = self._parse_if_expr_block(mode, "Expected '{' to start ELSE body")
            break
        return elseifs, else_body

    def _parse_else_if_expr_branch(self, mode):
        self._skip_newlines()
        self._expect(TT.SYMBOL, "(")
        condition = self._parse_expression(stop_tokens={")"}, stop_on_newline=False)
        self._expect(TT.SYMBOL, ")")
        body = self._parse_if_expr_block(mode, "Expected '{' to start ELSE IF body")
        return condition, body

    def _parse_name(self, allow_missing=False, *, preserve_case=False):
        name = self._parse_name_part(allow_missing=allow_missing, preserve_case=preserve_case)
        if name is None:
            return None

        while True:
            save = self.pos
            self._skip_newlines()
            separator = None
            if self.pos == self._ternary_separator:
                self.pos = save
                break
            if self._at(TT.SYMBOL, ":") or self._at(TT.SYMBOL, "::"):
                separator = self._advance().value
            if separator is None:
                self.pos = save
                break
            self._skip_newlines()
            part = self._parse_name_part(preserve_case=preserve_case)
            name = f"{name}{separator}{part}"
        return name

    def _parse_name_part(self, allow_missing=False, *, preserve_case=False):
        token = self._cur()
        if token.type == TT.IDENT:
            token = self._advance()
            raw = token.raw if token.raw is not None else token.value
            return str(raw) if preserve_case else str(raw).upper()
        if token.type == TT.STRING:
            return self._advance().value
        if token.type == TT.NUMBER:
            return str(self._advance().raw)
        if allow_missing:
            return None
        raise ParseError("Expected a name", token.line, token.col, token)

    def _parse_scalar_argument(self):
        token = self._cur()
        if token.type == TT.STRING:
            return QuotedScalar(self._advance().value)
        if token.type == TT.NUMBER:
            return self._advance().value
        if token.type == TT.IDENT:
            return self._advance().value
        if token.type == TT.SYMBOL and token.value == "[":
            return self._parse_bracketed_scalar_sequence()
        if token.type == TT.SYMBOL and token.value == "(":
            return self._parse_expression(stop_tokens={")"}, stop_on_newline=False)
        return self._advance().raw

    def _parse_bracketed_scalar_sequence(self, *, verbatim=False):
        start = self.pos
        self._expect(TT.SYMBOL, "[")
        parts = ["["]
        depth = 1
        while not self._at(TT.EOF) and depth > 0:
            token = self._advance()
            if token.type == TT.SYMBOL and token.value == "[":
                depth += 1
            elif token.type == TT.SYMBOL and token.value == "]":
                depth -= 1
            if not verbatim:
                parts.append("\n" if token.type == TT.NEWLINE else str(token.raw))
            if depth == 0:
                break
        return self._verbatim_tokens(start,self.pos) if verbatim else "".join(parts)

    def _consume_bracket_fallback_text(self):
        parts = ["["]
        depth = 1
        while not self._at(TT.EOF) and depth > 0:
            token = self._advance()
            if token.type == TT.SYMBOL and token.value == "[":
                depth += 1
            elif token.type == TT.SYMBOL and token.value == "]":
                depth -= 1
            parts.append("\n" if token.type == TT.NEWLINE else str(token.raw))
            if depth == 0:
                break
        return "".join(parts)

    def _collect_line_text(self, *, literal=False):
        start = self.pos
        parts = []
        while self._cur().type not in (TT.EOF, TT.NEWLINE):
            parts.append(str(self._advance().raw))
        self._match(TT.NEWLINE)
        if literal and "$" in parts:
            for i in range(1, len(parts)):
                if self.tokens[start + i - 1].end_offset != self.tokens[start + i].offset:
                    parts[i] = " " + parts[i]
            return "".join(parts).strip()
        return " ".join(parts).strip()

    def _collect_line_arguments(self, *, unknown_directive=False):
        args = []
        while self._cur().type not in (TT.EOF, TT.NEWLINE):
            if unknown_directive and self._at_symbol("(") and self._segmenter.closing_bracket(self.pos) is None:
                # Do not let a missing operand consume the next statement's head.
                statement = self._active_statement_cst()
                if statement is not None and self.tokens[statement.end].type != TT.EOF:
                    opening = self._cur()
                    raise ParseError("Expected ) to close expression", opening.line, opening.col, opening)
            args.append(self._parse_scalar_argument())
        self._match(TT.NEWLINE)
        return args

    def _parse_unknown(self, mode):
        token = self._cur()
        statement_cst = self._statement_cst_at_current(mode)
        if statement_cst is not None:
            statement_start = statement_cst.start
            statement_end = statement_cst.end
        else:
            statement_slice = self._segmenter.statement_slice(self.pos, mode)
            statement_start = statement_slice.start
            statement_end = statement_slice.end
        parts = []
        while self.pos < statement_end:
            parts.append(str(self._advance().raw))
        if statement_end == self.pos:
            self._match(TT.NEWLINE)
        skipped = " ".join(parts).strip()
        diagnostic = self._warn(
            "parser.unrecognized_statement",
            f"Skipped unrecognized content: {skipped[:80]}",
            token=token,
        )
        return ast.ErrorNode(
            message=str(diagnostic),
            skipped_text=skipped,
            **self._loc(token),
        )

    def _misplaced_if_end(self):
        def group(i, opening, closing):
            if self.tokens[i].type != TT.SYMBOL or self.tokens[i].raw != opening:
                return None
            depth = 1
            for j in range(i+1, self.length):
                t = self.tokens[j]
                if t.type == TT.SYMBOL:
                    depth += (t.raw == opening) - (t.raw == closing)
                    if depth == 0:
                        return j+1
            return None
        i, end = self.pos, None
        while self.tokens[i].type == TT.IDENT and self.tokens[i].value == "IF":
            cond = group(self._next_non_newline_index(i+1), "(", ")")
            body = group(self._next_non_newline_index(cond), "{", "}") if cond is not None else None
            if body is None:
                return end
            end = body
            i = self._next_non_newline_index(body)
            if self.tokens[i].type != TT.IDENT or self.tokens[i].value != "ELSE":
                break
            i = self._next_non_newline_index(i+1)
            extra = group(i, "{", "}")
            if extra is not None:
                return extra
        return end
