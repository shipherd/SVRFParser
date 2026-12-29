"""Statement-boundary helpers for SVRF token streams.

The parser historically embedded same-line statement and directive boundary
heuristics inline. This module centralizes that logic so statement segmentation
can evolve independently from expression parsing.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .boolean_geometry import and_head_after
from .command_dictionary import OP_STARTS, STMT_STARTS, compact_field_part, match_tokens
from .expression_heads import TRIE as _EXPRESSION_HEADS
from .keywords import _CONNECT_OPTIONS
from .name_syntax import NAME_PART_TYPES as _NAME_PART_TYPES, name_from_span, name_part_value, scan_name_end, spelled_name
from .preprocessor_schema import PREPROCESSOR_SCHEMA_REGISTRY
from .statement_cst import PropertyBlockHeader, RuleCheckHeader, StatementCst, StatementHead
from .statement_schema import STATEMENT_SCHEMA_REGISTRY
from .tokens import TokenType
from .trace_property import extent as trace_extent
from .rule_groups import extent as group_extent
from . import device_layers, rule_selection

TT = TokenType


@dataclass(frozen=True, slots=True)
class SegmenterConfig:
    directive_heads: frozenset[str]
    directive_same_line_heads: frozenset[str]
    directive_secondary_words: frozenset[str]
    top_level_line_heads: frozenset[str]
    top_level_same_line_heads: frozenset[str]
    expression_like_directive_heads: frozenset[str]
    rule_body_same_line_starters: frozenset[str]
    comparison_symbols: frozenset[str]
    arithmetic_symbols: frozenset[str]
    expression_operator_words: frozenset[str]
    expression_prefix_words: frozenset[str]
    modifier_starters: frozenset[str]
    prefix_boolean_ops: frozenset[str]
    group_continuation_keywords: frozenset[str]
    measurement_ops: frozenset[str] = frozenset()
    infix_words: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class StatementSlice:
    """Half-open token range [start, end); boundary tokens, including EOF, are excluded."""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class StatementUnit:
    mode: str
    parse_kind: str
    start: int
    end: int
    head_kind: str
    head_value: str | None
    leading_delimiter: str | None
    boundary_kind: str
    boundary_value: str | None
    continued_across_newline: bool
    head_end: int | None = None
    head_words: tuple[str, ...] | None = None

    @property
    def slice(self):
        return StatementSlice(start=self.start, end=self.end)


class StatementSegmenter:
    """Centralized statement start/boundary logic over a token stream."""

    def __init__(self, tokens, config: SegmenterConfig, source_text=""):
        self.tokens = tokens
        self.length = len(tokens)
        self.config = config
        self.source_text = source_text
        self._slice_cache = {}
        self._bracket_pairs = None
        self._unit_cache = {}
        self._cst_cache = {}
        self._clause_cst_cache = {}
        self._clause_builder = None
        self._head_index = -1
        self._head_match = None

    @staticmethod
    def _cache_key(start_idx, mode, stop_symbols=None, stop_preprocessors=None):
        return (
            start_idx,
            mode,
            frozenset(stop_symbols or ()),
            frozenset(stop_preprocessors or ()),
        )

    def closing_bracket(self, opening):
        """Index both expression delimiters; opaque bracket contents cannot close an outer group."""
        if self._bracket_pairs is None:
            brackets, groups, pairs = [], [], {}
            for i, token in enumerate(self.tokens):
                if token.type == TT.SYMBOL:
                    if token.raw == "[":
                        brackets.append(i)
                    elif token.raw == "]" and brackets:
                        start = brackets.pop()
                        pairs[start] = i
                        while groups and groups[-1] > start:
                            groups.pop()
                    elif token.raw == "(":
                        groups.append(i)
                    elif token.raw == ")" and groups and (not brackets or groups[-1] > brackets[-1]):
                        pairs[groups.pop()] = i
                    elif token.raw == "}" and not brackets:
                        groups.clear()
            self._bracket_pairs = pairs
        return self._bracket_pairs.get(opening)

    def _group_recovery_boundary(self, idx, stop_symbols):
        token = self.tokens[idx]
        if token.type in {TT.PREPROCESSOR, TT.RULE_COMMENT} or token.raw in stop_symbols:
            return True
        return self.can_start_expression_token(token) and not self.boolean_rhs_at(idx)

    def unclosed_group(self, statement):
        """Only reinterpret expressions and VARIABLE values, never opaque fields or rule bodies."""
        variable = statement.head is not None and statement.head.words == ("VARIABLE",)
        if not variable and statement.parse_kind not in {"assignment", "expression_statement"}:
            return None
        if self._token_at(statement.end).type == TT.EOF:
            return None
        i, opening = statement.start, None
        while i < statement.end:
            token = self.tokens[i]
            if token.raw in {"(", "["}:
                close = self.closing_bracket(i)
                if close is not None:
                    i = close
                elif token.raw == "[":
                    return None  # The bracket parser owns its own recovery.
                else:
                    opening = token
            i += 1
        return opening

    def _token_at(self, idx):
        if 0 <= idx < self.length:
            return self.tokens[idx]
        return self.tokens[-1]

    def next_non_newline_index(self, idx):
        while idx < self.length and self.tokens[idx].type == TT.NEWLINE:
            idx += 1
        return idx

    def next_non_newline_token(self, idx):
        idx = self.next_non_newline_index(idx)
        if idx >= self.length:
            return None
        return self.tokens[idx]

    def expression_head(self, idx):
        """Match the longest operator head and return its physical end, without consuming anything."""
        if idx == self._head_index:
            return self._head_match
        i = idx
        branch = _EXPRESSION_HEADS
        found = (None, (), idx)
        while i < self.length and self.tokens[i].type == TT.IDENT:
            branch = branch.get(self.tokens[i].value)
            if branch is None:
                break
            i += 1
            if None in branch:
                kind, words = branch[None]
                found = kind, words, i
                if len(branch) == 1:
                    break
            if i < self.length and self.tokens[i].type == TT.NEWLINE:
                i = self.next_non_newline_index(i)
                token = self._token_at(i)
                if (token.type != TT.IDENT or token.value not in branch
                        or self.starts_assignment_at(i) or self.starts_rule_check_at(i, "top")):
                    break
        self._head_index, self._head_match = idx, found
        return found

    def previous_non_newline_index(self, idx):
        while idx >= 0 and self.tokens[idx].type == TT.NEWLINE:
            idx -= 1
        return idx

    def can_start_expression_token(self, token):
        if token.type in (TT.IDENT, TT.NUMBER, TT.STRING):
            return True
        return token.type == TT.SYMBOL and token.value in {"(", "[", "-", "+", "!", "~", "$"}

    def token_allows_group_continuation(self, token):
        if token is None:
            return False
        if token.type == TT.SYMBOL:
            return token.value in (
                {"(", "[", ",", "?", ":", "="} | self.config.arithmetic_symbols
                | self.config.comparison_symbols
            )
        if token.type != TT.IDENT:
            return False
        return token.value in self.config.group_continuation_keywords

    def continues_rhs_across_newline(self, newline_idx):
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return False
        op = self.previous_non_newline_index(newline_idx - 1)
        if op > 0 and self.tokens[op].type == TT.IDENT and self.tokens[op].value in self.config.prefix_boolean_ops:
            # Only an infix head: neither a prefix list nor a DFM OR command.
            left = self.tokens[op - 1]
            if (left.type in _NAME_PART_TYPES or left.raw in {")", "]"}) and not (
                    left.type == TT.IDENT and left.value == "DFM"):
                return self.boolean_rhs_at(next_idx)
        nxt = self.tokens[next_idx]
        if not self.can_start_expression_token(nxt):
            return False
        if not self.starts_line_statement_at(next_idx):
            return True
        if (nxt.type == TT.IDENT and nxt.value in OP_STARTS
                and not self.starts_assignment_at(next_idx) and not self.starts_rule_check_at(next_idx, "top")):
            hit = match_tokens(self.tokens, next_idx)
            return bool(hit and hit[0].route == "operation")
        return False

    def boolean_rhs_at(self, idx, *, grouped=False):
        """A pending infix owns a wrapped input, not an independent operation."""
        token = self._token_at(idx)
        if not self.can_start_expression_token(token):
            return False
        if not grouped and token.raw == "[":
            head = self.next_non_newline_token(idx + 1)
            return not (head and head.type == TT.IDENT and head.value == "PROPERTY")
        if grouped or self._token_at(idx + 1).raw in {":", "::"}:
            return not self.starts_assignment_at(idx) and not self.starts_rule_check_at(idx, "top")
        if self.starts_line_statement_at(idx) or self.starts_operation_at(idx):
            return False
        # A numeric layer also supplies a prefix operation's input (COPY 1).
        return not (token.type == TT.IDENT and token.value in self.config.expression_prefix_words
                    and self._token_at(idx + 1).type == TT.NUMBER)

    def continues_indented_expression_across_newline(
        self,
        newline_idx,
        anchor_col,
        allow_parenthesized=False,
    ):
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return False
        nxt = self.tokens[next_idx]
        return (
            self.can_start_expression_token(nxt)
            and (allow_parenthesized or nxt.col > anchor_col)
            and not self.starts_line_statement_at(next_idx)
        )

    def continues_directive_across_newline(self, newline_idx):
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return False
        nxt = self.tokens[next_idx]
        return nxt.type == TT.SYMBOL and nxt.value == "["

    def continues_operation_across_newline(self, newline_idx):
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return False
        nxt = self.tokens[next_idx]
        if nxt.type == TT.IDENT and (self.starts_assignment_at(next_idx) or self.starts_rule_check_at(next_idx, "top")):
            return False
        if nxt.type == TT.IDENT and nxt.value in self.config.modifier_starters:
            following = self._token_at(next_idx + 1)
            if following.type == TT.IDENT and following.value in self.config.infix_words:
                return False
        if nxt.type == TT.IDENT and nxt.value == "LAYER":
            name = self._token_at(next_idx + 1)
            end = self.scan_name_end(next_idx + 1)
            if (name.type == TT.IDENT and name.value in {"MAP", "RESOLUTION"}
                    or end is not None and self._token_at(end).type == TT.NUMBER):
                return False
        if nxt.type == TT.SYMBOL and nxt.value == "[":
            return True
        if nxt.type == TT.SYMBOL and nxt.value in self.config.comparison_symbols:
            return True
        if nxt.type == TT.IDENT and nxt.value in self.config.modifier_starters:
            return not self.starts_operation_at(next_idx)
        return False

    def starts_operation_at(self, idx):
        token = self._token_at(idx)
        if token.type != TT.IDENT or token.value not in self.config.expression_prefix_words:
            return False
        next_idx = self.next_non_newline_index(idx + 1)
        operand = self._token_at(next_idx)
        if (token.value in {"INSIDE", "OUTSIDE"} and operand.type == TT.IDENT
                and operand.value == "EDGE"):
            # A complete prefix pair owns both inputs. With only one input
            # the same words can continue an infix operation on the prior line.
            left = self.next_non_newline_index(next_idx + 1)
            end = self._simple_input_end(left)
            if end is None or self.starts_assignment_at(left) or self.starts_rule_check_at(left, "top"):
                return False
            right = self.next_non_newline_index(end)
            if self._simple_input_end(right) is None:
                return False
            if self.starts_line_statement_at(right):
                after = self._token_at(right + 1)
                return (self._token_at(right - 1).type != TT.NEWLINE
                        and (after.type in {TT.NEWLINE, TT.EOF} or after.raw == "}"))
            if self._token_at(self.next_non_newline_index(right + 1)).raw in {":", "::"}:
                return True
            return not (self.infix_after_input(right) or self.starts_infix_line(right))
        if token.value == "NOT" and operand.type == TT.IDENT and operand.value == "CONNECTED":
            after = self._token_at(self.next_non_newline_index(next_idx + 1))
            if after.type == TT.SYMBOL and after.value in {":", "::"}:
                return True
        if token.value == "DFM" and operand.type == TT.IDENT and operand.value != "SPEC":
            return True
        if token.value == "RECTANGLE" and operand.type == TT.IDENT and operand.value == "ENCLOSURE":
            return True
        if token.value in {"CONVEX", "EXPAND"} and operand.type == TT.IDENT and operand.value == "EDGE":
            return self.can_start_expression_token(self._token_at(self.next_non_newline_index(next_idx + 1)))
        if token.value == "WITH" and operand.type == TT.IDENT and operand.value in {"TEXT", "WIDTH", "EDGE", "NEIGHBOR"}:
            next_idx = self.next_non_newline_index(next_idx + 1)
            operand = self._token_at(next_idx)
        if operand.type == TT.SYMBOL:
            return operand.value == "("
        if operand.type == TT.STRING:
            return True
        return operand.type == TT.IDENT and (
            token.value in self.config.measurement_ops
            or operand.value not in self.config.modifier_starters
        )

    def continues_nonstatement_expression_across_newline(self, newline_idx, mode):
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return False
        nxt = self.tokens[next_idx]
        return (
            self.can_start_expression_token(nxt)
            and not self.starts_statement_at(next_idx, mode)
            and not self.starts_operation_at(next_idx)
        )

    def continues_copy_input(self, newline_idx):
        i = self.next_non_newline_index(newline_idx + 1)
        if self.starts_line_statement_at(i) or self.starts_operation_at(i):
            return False
        end = self._simple_input_end(i)
        return end is not None and not self.infix_after_input(end)

    def starts_infix_line(self, i):
        end = self._simple_input_end(i)
        return end is not None and self._token_at(end-1).type != TT.NEWLINE and self.infix_after_input(end)

    def _simple_input_end(self, i):
        end = self.scan_name_end(i)
        if end is None:
            t = self._token_at(i)
            if t.type != TT.SYMBOL or t.value != "(":
                return None
            depth = 1
            end = i + 1
            while depth:
                token = self._token_at(end)
                if token.type in (TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT):
                    return None
                if token.type == TT.SYMBOL:
                    if token.value in {"{", "}"}:
                        return None
                    depth += (token.value == "(") - (token.value == ")")
                end += 1
        return end

    def infix_after_input(self, end):
        following = self._token_at(end)
        return following.type == TT.IDENT and (
            following.value in self.config.expression_operator_words or following.value in {"NOT", "NET"}
        )

    def property_header_newline_action(self, newline_idx, stop_preprocessors=None):
        stop_preprocessors = set(stop_preprocessors or ())
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return ("eof", next_idx)
        nxt = self.tokens[next_idx]
        if nxt.type == TT.PREPROCESSOR and nxt.value in stop_preprocessors:
            return ("stop_preprocessor", next_idx)
        if self.starts_assignment_at(next_idx):
            return ("body", next_idx)
        return ("continue", next_idx)

    def continues_across_newline(self, newline_idx):
        next_idx = self.next_non_newline_index(newline_idx + 1)
        if next_idx >= self.length:
            return False
        nxt = self.tokens[next_idx]
        prev_idx = self.previous_non_newline_index(newline_idx - 1)
        prev = self.tokens[prev_idx] if prev_idx >= 0 else None

        if nxt.type == TT.SYMBOL and nxt.value in {"?", ":"}:
            return True
        if (prev and prev.type == TT.IDENT and prev.value in self.config.prefix_boolean_ops
                and self.can_start_expression_token(nxt)):
            return self.continues_rhs_across_newline(newline_idx)
        if nxt.type == TT.SYMBOL and nxt.value in {"[", "("}:
            if nxt.value == "(" and prev_idx > 0 and prev.value == "NET" and self._token_at(prev_idx - 1).value == "BY":
                return False
            return self.token_allows_group_continuation(prev)
        if prev is not None:
            if (
                prev.type == TT.SYMBOL
                and (
                    prev.value in ({"?", ":", "="} | self.config.arithmetic_symbols)
                    or prev.value in self.config.comparison_symbols
                )
                and self.continues_rhs_across_newline(newline_idx)
            ):
                return True
        if nxt.type == TT.SYMBOL and (
            nxt.value in self.config.comparison_symbols
            or nxt.value in self.config.arithmetic_symbols
        ):
            return True
        if (
            nxt.type == TT.IDENT
            and nxt.value in self.config.modifier_starters
            and not self.starts_line_statement_at(next_idx)
            and not self.starts_operation_at(next_idx)
            and not (self._token_at(next_idx + 1).type == TT.IDENT and
                     self._token_at(next_idx + 1).value in self.config.infix_words)
        ):
            return True
        return False

    def scan_name_end(self, idx):
        return scan_name_end(self.tokens, idx, self.length)

    def _name_from_span(self, start, end):
        return name_from_span(self.tokens, start, end)

    def scan_name(self, idx):
        end = self.scan_name_end(idx)
        return None if end is None else (self._name_from_span(idx, end), end)

    def scan_rule_check_header(self, idx):
        end = self.scan_name_end(idx)
        if end is not None and end < self.length:
            token = self.tokens[end]
            if token.type == TT.SYMBOL and token.value == "{":
                return RuleCheckHeader(
                    name=spelled_name(self.tokens, idx, end, self._name_from_span(idx, end)),
                    body_start=self.next_non_newline_index(end + 1),
                )
        # A compact label can span several tokens, but never a gap between its parts.
        if idx + 1 < self.length:
            first, following = self.tokens[idx], self.tokens[idx + 1]
            if (first.type in _NAME_PART_TYPES and following.offset == first.end_offset
                    and (following.type in _NAME_PART_TYPES or
                         (following.type == TT.SYMBOL and following.value in {":", "::"}))):
                return self.scan_compact_rule_check_header(idx)
        return None

    def scan_compact_rule_check_header(self, idx):
        if idx >= self.length:
            return None

        start = idx
        first = self._token_at(idx)
        if first.type == TT.STRING:
            next_idx = self.next_non_newline_index(idx + 1)
            token = self._token_at(next_idx)
            if token.type != TT.SYMBOL or token.value != "{":
                return None
            body_start = self.next_non_newline_index(next_idx + 1)
            return RuleCheckHeader(name=spelled_name(self.tokens, start, next_idx, first.value), body_start=body_start)

        part = name_part_value(first)
        if part is None:
            return None

        parts = [part]
        prev = first
        idx += 1
        while idx < self.length:
            token = self._token_at(idx)
            if token.type == TT.NEWLINE:
                next_idx = self.next_non_newline_index(idx + 1)
                token = self._token_at(next_idx)
                if token.type == TT.SYMBOL and token.value == "{":
                    idx = next_idx
                    break
                return None
            if token.type == TT.SYMBOL and token.value == "{":
                break
            if token.offset != prev.end_offset:
                return None
            if token.type == TT.SYMBOL and token.value in {":", "::"}:
                parts.append(token.value)
            else:
                part = name_part_value(token)
                if part is None:
                    return None
                parts.append(part)
            prev = token
            idx += 1

        token = self._token_at(idx)
        if token.type != TT.SYMBOL or token.value != "{":
            return None
        body_start = self.next_non_newline_index(idx + 1)
        return RuleCheckHeader(name=spelled_name(self.tokens, start, idx, "".join(parts)), body_start=body_start)

    def scan_property_block_header(self, idx, stop_preprocessors=None):
        stop_preprocessors = set(stop_preprocessors or ())
        token = self._token_at(idx)
        if token.type != TT.SYMBOL or token.value != "[":
            return None
        prop_idx = self.next_non_newline_index(idx + 1)
        prop_token = self._token_at(prop_idx)
        if prop_token.type != TT.IDENT or prop_token.value != "PROPERTY":
            return None

        idx = prop_idx + 1
        properties = []
        expecting_name = True
        while idx < self.length:
            token = self._token_at(idx)
            if token.type == TT.NEWLINE:
                action, next_idx = self.property_header_newline_action(
                    idx,
                    stop_preprocessors=stop_preprocessors,
                )
                if action == "eof":
                    return PropertyBlockHeader(properties=tuple(properties), body_start=next_idx)
                if action in {"stop_preprocessor", "body"}:
                    return PropertyBlockHeader(properties=tuple(properties), body_start=next_idx)
                idx += 1
                continue
            if token.type == TT.PREPROCESSOR:
                return PropertyBlockHeader(properties=tuple(properties), body_start=idx)
            if token.type == TT.SYMBOL and token.value == ",":
                expecting_name = True
                idx += 1
                continue
            if expecting_name:
                part = name_part_value(token)
                if part is not None:
                    properties.append(part)
                    expecting_name = False
                    idx += 1
                    continue
            break
        if idx < self.length and self.tokens[idx].type == TT.NEWLINE:
            idx += 1
        return PropertyBlockHeader(properties=tuple(properties), body_start=idx)

    def starts_assignment_at(self, idx):
        end = self.scan_name_end(idx)
        if end is None or end >= self.length:
            return False
        token = self.tokens[end]
        return token.type == TT.SYMBOL and token.value == "="

    def starts_rule_check_at(self, idx, mode):
        if mode != "top" or idx >= self.length:
            return False
        return self.scan_rule_check_header(idx) is not None

    def starts_line_statement_at(self, idx):
        if idx >= self.length:
            return False
        token = self.tokens[idx]
        if token.type == TT.PREPROCESSOR:
            return True
        if token.type in (TT.STRING, TT.NUMBER):
            return self.starts_assignment_at(idx) or self.starts_rule_check_at(idx, "top")
        if token.type != TT.IDENT:
            return False
        if self.starts_assignment_at(idx) or self.starts_rule_check_at(idx, "top"):
            return True
        if token.value == "CAPACITANCE" and match_tokens(self.tokens, idx):
            return True
        if token.value in self.config.top_level_line_heads:
            return True
        return (
            token.value in self.config.directive_heads
            and token.value not in self.config.expression_like_directive_heads
        )

    def looks_like_same_line_top_directive_at(self, idx):
        if idx >= self.length:
            return False
        token = self.tokens[idx]
        if token.type != TT.IDENT or token.value not in self.config.directive_same_line_heads:
            return False
        nxt = self.next_non_newline_token(idx + 1)
        return nxt is not None and nxt.type == TT.IDENT and nxt.value in self.config.directive_secondary_words

    def starts_same_line_statement_at(self, idx, mode):
        if idx >= self.length:
            return False
        token = self.tokens[idx]
        if token.type in (TT.EOF, TT.NEWLINE):
            return False
        if token.type == TT.PREPROCESSOR:
            return True
        if token.type == TT.SYMBOL:
            return False

        if mode == "top":
            if token.type != TT.IDENT:
                return False
            if self.starts_assignment_at(idx) or self.starts_rule_check_at(idx, "top"):
                return True
            if token.value in self.config.top_level_same_line_heads:
                return True
            if token.value == "CAPACITANCE" and match_tokens(self.tokens, idx):
                return True
            if token.value == "TRACE":
                nxt = self.next_non_newline_token(idx + 1)
                return nxt is not None and nxt.type == TT.IDENT and nxt.value == "PROPERTY"
            return self.looks_like_same_line_top_directive_at(idx)

        if mode in {"rule", "macro", "property"}:
            if token.type != TT.IDENT:
                return False
            if self.starts_assignment_at(idx):
                return True
            if mode in {"macro", "property"} and token.value == "IF":
                return True
            return token.value in self.config.rule_body_same_line_starters

        return False

    def at_statement_boundary(self, idx, mode, allow_same_line_statement=False):
        token = self._token_at(idx)
        if token.type in (TT.EOF, TT.NEWLINE, TT.PREPROCESSOR):
            return True
        if token.type == TT.SYMBOL and token.value in {"}", "]", ")"}:
            return True
        if allow_same_line_statement and self.starts_same_line_statement_at(idx, mode):
            return True
        return False

    def at_directive_boundary(self, idx):
        token = self._token_at(idx)
        if token.type in (TT.EOF, TT.NEWLINE, TT.PREPROCESSOR):
            return True
        if token.type == TT.SYMBOL and token.value in {"}", "]", ")"}:
            return True
        if self.starts_assignment_at(idx) or self.starts_rule_check_at(idx, "top"):
            return True
        return self.looks_like_same_line_top_directive_at(idx)

    def layer_name_tail(self, start):
        """Include a dangling separator, but not a new declaration after it."""
        i = start
        while True:
            sep = self.next_non_newline_index(i + 1)
            if self._token_at(sep).type != TT.SYMBOL or self.tokens[sep].value not in {":", "::"}:
                return i + 1
            i = self.next_non_newline_index(sep + 1)
            if self._token_at(i).type not in _NAME_PART_TYPES:
                return sep + 1
            if i != sep + 1:
                following = self._token_at(i + 1)
                if (self.starts_assignment_at(i) or self.starts_rule_check_at(i, "top") or
                        following.type in _NAME_PART_TYPES and self.starts_line_statement_at(i)
                        and not (following.type == TT.IDENT and following.value in _CONNECT_OPTIONS)):
                    return sep + 1

    def _connect_resistance_at(self, i):
        # Even a complete keyword pair can be two layer names. Look for the
        # bracketed value after the operands, leaving its contents to the directive.
        hit = match_tokens(self.tokens, i)
        if not hit or hit[0].route != "statement":
            return False
        command, end = hit
        connection = command.name == "RESISTANCE CONNECTION"
        pos = self.next_non_newline_index(end)
        # CONNECTION takes two layers or VIANAME and a via, optionally both.
        for _ in range(2 if connection else command.min_args):
            pos = self.scan_name_end(pos)
            if pos is None:
                return False
        if connection and self._token_at(pos).type == TT.IDENT and self._token_at(pos).value == "VIANAME":
            pos = self.scan_name_end(self.next_non_newline_index(pos + 1))
            if pos is None:
                return False
        return self._token_at(pos).raw == "["

    def layer_list_end(self, i, *, connect_options, fixed_count=0):
        count = 0
        while True:
            j = self.next_non_newline_index(i)
            if fixed_count and count >= fixed_count and j != i:
                return j
            t = self._token_at(j)
            if t.type not in _NAME_PART_TYPES:
                if (t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT} or j != i or
                        t.type == TT.SYMBOL and t.value in {"(", "[", "{", ")", "]", "}"}):
                    return j
                i = j+1  # Include malformed punctuation in this statement's recovery span.
                continue
            tail = self.layer_name_tail(j)
            if self.tokens[tail - 1].type != TT.SYMBOL:
                after = self._token_at(self.next_non_newline_index(tail))
                if (after.type == TT.SYMBOL and after.value in {"=", "{"} or
                        self.starts_rule_check_at(j, "top")):
                    return j
            option = connect_options and t.type == TT.IDENT and tail == j+1 and t.value in _CONNECT_OPTIONS
            if not option:
                if connect_options and tail == j+1 and t.value == "RESISTANCE" and self._connect_resistance_at(j):
                    return j
                if tail == j+1 and (self.starts_same_line_statement_at(j, "top") or self.starts_operation_at(j)
                                    or j != i and self.starts_line_statement_at(j)):
                    return j
                # A new line can start a separate infix expression. BY belongs
                # to the connectivity grammar, not to that lookahead.
                nxt = self._token_at(tail)
                if j != i and nxt.type == TT.IDENT and not (connect_options and nxt.value in _CONNECT_OPTIONS) and (
                        nxt.value in self.config.infix_words or nxt.value in {"NOT", "NET"}):
                    return j
            i = tail
            count += 1

    def _standalone_command_at(self, idx, *, operations=False):
        prev = self.tokens[idx-1]
        if prev.raw in {":", "::", "="} or prev.end_offset == self.tokens[idx].offset:
            return False
        hit = match_tokens(self.tokens, idx)
        if not hit or not operations and hit[0].kind != "statement":
            return False
        end = hit[1]
        tail = self._token_at(end)
        if self.tokens[end-1].end_offset == tail.offset and compact_field_part(tail, path=True):
            return False
        return self._token_at(self.next_non_newline_index(end)).raw not in {":", "::"}

    def _can_extend_with_arithmetic(self, start, newline, head_kind):
        # A leading sign on the next line must not turn unrecognized text
        # into an expression or supply arguments to an incomplete command.
        if head_kind == "expression":
            return self._looks_like_expression_slice(StatementSlice(start, newline))
        if head_kind == "directive":
            return match_tokens(self.tokens, start) is not None
        return True

    def statement_slice(self, start_idx, mode, stop_symbols=None, stop_preprocessors=None):
        cache_key = self._cache_key(start_idx, mode, stop_symbols, stop_preprocessors)
        cached = self._slice_cache.get(cache_key)
        if cached is not None:
            return cached
        stop_symbols = cache_key[2]
        stop_preprocessors = cache_key[3]
        idx = start_idx
        head_kind, head_value = self._classify_head(start_idx, mode)
        if mode in {"top","macro"} and head_value in {"DFM","DRC","ERC"}:
            hit = match_tokens(self.tokens,start_idx)
            if hit and hit[0].name in rule_selection.CHECK_SELECTIONS:
                result = StatementSlice(start_idx, rule_selection.extent(self, hit[0].name, hit[1]))
                self._slice_cache[cache_key] = result
                return result
        if mode in {"top","macro"} and head_kind == "statement_head" and head_value == "GROUP":
            result = StatementSlice(start_idx, group_extent(self, start_idx+1))
            self._slice_cache[cache_key] = result
            return result
        if head_kind == "statement_head" and head_value == "TRACE" and self._token_at(start_idx+1).value == "PROPERTY":
            result = StatementSlice(start_idx, trace_extent(self, start_idx+2))
            self._slice_cache[cache_key] = result
            return result
        if mode in {"top", "macro"} and head_kind in {"directive", "statement_head"} and head_value == "ATTACH":
            result = StatementSlice(start_idx, self.layer_list_end(start_idx+1, connect_options=False, fixed_count=2))
            self._slice_cache[cache_key] = result
            return result
        if mode == "top" and head_kind == "statement_head" and head_value in {"CONNECT", "SCONNECT"}:
            result = StatementSlice(start_idx, self.layer_list_end(start_idx+1, connect_options=True))
            self._slice_cache[cache_key] = result
            return result
        if mode in {"top", "macro"} and head_kind in {"directive", "statement_head"} and head_value == "LABEL":
            hit = match_tokens(self.tokens, start_idx)
            if hit and hit[0].name == "LABEL ORDER":
                result = StatementSlice(start_idx, self.layer_list_end(hit[1], connect_options=False))
                self._slice_cache[cache_key] = result
                return result
        disconnect = mode == "top" and head_kind == "statement_head" and head_value == "DISCONNECT"
        # A single name can be an expression. Two or more bare fields without
        # an operator are unknown content, not operands of the next command.
        unknown = mode == "top" and head_kind == "unknown"
        bare_fields = (mode == "top" and head_kind == "expression"
                       and self.tokens[start_idx].type == TT.IDENT
                       and head_value not in self.config.expression_prefix_words
                       and not match_tokens(self.tokens, start_idx))
        consumed = False
        leading_name = self.scan_name_end(start_idx) if head_kind == "expression" else None
        suppress_same_line_break = False
        paren_depth = 0
        group_start = None
        bracket_depth = 0
        brace_depth = 0

        while idx < self.length:
            token = self.tokens[idx]
            depth_zero = paren_depth == 0 and bracket_depth == 0 and brace_depth == 0
            if token.type == TT.EOF:
                break

            if group_start is not None and not bracket_depth and not brace_depth:
                if token.type == TT.NEWLINE or token.raw in stop_symbols:
                    after = self.next_non_newline_index(idx)
                    if self._group_recovery_boundary(after, stop_symbols):
                        if self.closing_bracket(group_start) is None:
                            idx = after
                            break
                        group_start = None  # The balanced group owns all its internal lines.

            if consumed and depth_zero:
                if token.type == TT.NEWLINE:
                    if leading_name and (after := self.next_non_newline_index(idx + 1)) < leading_name:
                        idx = after
                        suppress_same_line_break = True
                        continue
                    if head_kind == "directive" and self.continues_directive_across_newline(idx):
                        idx = self.next_non_newline_index(idx + 1)
                        suppress_same_line_break = True
                        continue
                    if self.continues_across_newline(idx):
                        after = self.next_non_newline_index(idx + 1)
                        nxt = self._token_at(after)
                        if (mode == "top" and token.line == self.tokens[start_idx].line
                                and nxt.type == TT.SYMBOL and nxt.value in self.config.arithmetic_symbols
                                and not self._can_extend_with_arithmetic(start_idx, idx, head_kind)):
                            idx = after
                            break
                        idx = after
                        suppress_same_line_break = True
                        continue
                    idx = self.next_non_newline_index(idx + 1)
                    break
                if token.type == TT.PREPROCESSOR:
                    if not stop_preprocessors or token.value in stop_preprocessors:
                        break
                if token.type == TT.SYMBOL:
                    if token.value in stop_symbols or token.value in {"}", "]", ")"}:
                        break
                if not suppress_same_line_break and head_kind == "directive" and self.at_directive_boundary(idx):
                    break
                # DISCONNECT has no fields. Keep stray arguments for validation up to a real command.
                recovering = not suppress_same_line_break and (unknown or bare_fields and idx > start_idx + 1)
                if (disconnect or recovering) and token.type == TT.IDENT and self._standalone_command_at(idx, operations=unknown):
                    break
                if recovering and token.type in (TT.STRING, TT.NUMBER) and self.starts_line_statement_at(idx):
                    break
                if (
                    not suppress_same_line_break
                    and head_kind != "directive"
                    and self.starts_same_line_statement_at(idx, mode)
                ):
                    prev_idx = self.previous_non_newline_index(idx - 1)
                    prev = self.tokens[prev_idx] if prev_idx >= 0 else None
                    if not self.token_allows_group_continuation(prev):
                        break

            if bare_fields and (token.type not in _NAME_PART_TYPES or
                                token.type == TT.IDENT and token.value in self.config.expression_operator_words):
                bare_fields = False
            if token.type == TT.SYMBOL:
                if token.value == "(":
                    if depth_zero and (head_kind in {"assignment", "expression"}
                                       or head_kind in {"statement_head", "directive"} and head_value == "VARIABLE"
                                       or head_kind == "preprocessor"
                                       and PREPROCESSOR_SCHEMA_REGISTRY.match(head_value).name == "generic"):
                        group_start = idx
                    paren_depth += 1
                elif token.value == "[":
                    bracket_depth += 1
                elif token.value == "{":
                    brace_depth += 1
                elif token.value == ")" and paren_depth > 0:
                    paren_depth -= 1
                    if not paren_depth:
                        group_start = None
                elif token.value == "]" and bracket_depth > 0:
                    bracket_depth -= 1
                elif token.value == "}" and brace_depth > 0:
                    brace_depth -= 1

            idx += 1
            consumed = True
            suppress_same_line_break = False

        statement_slice = StatementSlice(start=start_idx, end=idx)
        self._slice_cache[cache_key] = statement_slice
        return statement_slice

    def _classify_head(self, idx, mode):
        token = self._token_at(idx)
        if token.type == TT.PREPROCESSOR:
            return ("preprocessor", token.value)
        if token.type == TT.SYMBOL:
            if token.value == "[":
                nxt = self.next_non_newline_token(idx + 1)
                if nxt is not None and nxt.type == TT.IDENT and nxt.value == "PROPERTY":
                    return ("property_block", "PROPERTY")
            if mode != "property" and token.value in self.config.comparison_symbols and and_head_after(self, idx) is not None:
                return ("expression", token.value)
            if self.can_start_expression_token(token):
                return ("expression", token.value)
            return ("unknown", str(token.raw))
        if self.starts_assignment_at(idx):
            return ("assignment", token.value if token.type == TT.IDENT else str(token.raw))
        if self.starts_rule_check_at(idx, mode):
            return ("rule_check", token.value if token.type == TT.IDENT else str(token.raw))
        if token.type == TT.IDENT:
            next_token = self._token_at(idx + 1)
            if token.value == "DEVICE" and mode != "property" and device_layers.starts_at(self.tokens, idx):
                return ("expression", token.value)
            if self._token_at(self.next_non_newline_index(idx+1)).raw in {":", "::"}:
                return ("expression", token.value)
            if token.value == "FLATTEN" and next_token.type == TT.IDENT and next_token.value in {"CELL", "INSIDE"}:
                return ("directive", token.value)
            span = STATEMENT_SCHEMA_REGISTRY.head_span(self.tokens, idx, self.next_non_newline_index)
            if span is not None and len(span[1]) > 1 and STATEMENT_SCHEMA_REGISTRY.match(mode, span[1]) is not None:
                return ("statement_head", token.value)
            if mode == "top" and token.value in self.config.top_level_line_heads:
                return ("statement_head", token.value)
            if mode == "macro" and token.value == "GROUP":
                return ("statement_head", token.value)
            if mode in {"macro", "property"} and token.value == "IF":
                return ("statement_head", token.value)
            if mode in {"macro", "rule"} and token.value == "INCLUDE" and next_token.raw != "{":
                return ("statement_head", token.value)
            if mode in {"rule", "macro", "property"} and token.value in self.config.rule_body_same_line_starters:
                return ("statement_head", token.value)
            if mode in {"top", "macro"} and token.value == "CAPACITANCE" and match_tokens(self.tokens, idx):
                return ("directive", token.value)
            if token.value in self.config.directive_heads and token.value not in self.config.expression_like_directive_heads:
                # An exact operation head takes priority over its directive family.
                if token.value in OP_STARTS:
                    hit = match_tokens(self.tokens, idx)
                    if hit and hit[0].route == "operation":
                        return ("expression", token.value)
                return ("directive", token.value)
            return ("expression", token.value)
        if token.type in (TT.STRING, TT.NUMBER):
            return ("expression", str(token.raw))
        return ("unknown", str(token.raw))

    def _looks_like_expression_slice(self, statement_slice):
        start = statement_slice.start
        end = statement_slice.end
        if start >= end:
            return False
        token = self.tokens[start]
        if not self.can_start_expression_token(token):
            return (token.type == TT.SYMBOL and token.value in self.config.comparison_symbols
                    and and_head_after(self, start) is not None)
        if self.starts_assignment_at(start) or self.starts_rule_check_at(start, "top"):
            return False

        if token.type == TT.IDENT and token.value in OP_STARTS:
            hit = match_tokens(self.tokens, start)
            if hit and hit[0].route == "operation":
                return True
        saw_operator = False
        idx = start
        while idx < end:
            token = self.tokens[idx]
            if token.type in (TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT):
                break
            if token.type == TT.NEWLINE:
                idx += 1
                continue
            if token.type == TT.SYMBOL and token.value in {"}", "]"}:
                break
            if token.type == TT.SYMBOL and token.value in {"?", ":"}:
                saw_operator = True
            elif token.type == TT.SYMBOL and (
                token.value in self.config.comparison_symbols
                or token.value in self.config.arithmetic_symbols
                or token.value == "="
            ):
                saw_operator = True
            elif token.type == TT.IDENT and token.value in self.config.expression_operator_words:
                if idx != start or token.value in self.config.expression_prefix_words:
                    saw_operator = True
            idx += 1
        if saw_operator:
            return True
        if self.tokens[start].type not in (TT.IDENT, TT.NUMBER, TT.STRING):
            return False
        name_end = self.scan_name_end(start)
        return name_end is not None and name_end >= end

    def _classify_parse_kind(self, statement_slice, mode, head_kind):
        if head_kind in {"preprocessor", "property_block", "rule_check", "assignment", "directive"}:
            return head_kind
        if head_kind == "statement_head":
            return "statement_head"
        if head_kind == "expression":
            if mode in {"rule", "macro", "property"}:
                return "expression_statement"
            if mode == "top" and self._looks_like_expression_slice(statement_slice):
                return "expression_statement"
            return "unknown"
        return "unknown"

    def starts_statement_at(self, idx, mode):
        if idx >= self.length:
            return False
        token = self.tokens[idx]
        if token.type in (TT.EOF, TT.NEWLINE):
            return False
        if token.type == TT.SYMBOL and token.value in {"}", "]", ")"}:
            return False
        return self.statement_unit(idx, mode).parse_kind != "unknown"

    def looks_like_expression_statement_at(self, idx, mode):
        if idx >= self.length:
            return False
        token = self.tokens[idx]
        if token.type in (TT.EOF, TT.NEWLINE):
            return False
        return self.statement_unit(idx, mode).parse_kind == "expression_statement"

    def _leading_delimiter(self, start_idx):
        prev_idx = self.previous_non_newline_index(start_idx - 1)
        if prev_idx < 0:
            return None
        prev = self.tokens[prev_idx]
        if prev.type == TT.SYMBOL and prev.value in {"{", "[", "("}:
            return prev.value
        return None

    def _classify_head_span(self, idx, head_kind):
        token = self._token_at(idx)
        if token.type == TT.PREPROCESSOR:
            return idx + 1, (token.value,)
        if token.type == TT.SYMBOL and token.value == "[" and head_kind == "property_block":
            next_idx = self.next_non_newline_index(idx + 1)
            next_token = self._token_at(next_idx)
            if next_token.type == TT.IDENT:
                return next_idx + 1, ("[", next_token.value)
            return idx + 1, ("[",)
        if token.type != TT.IDENT:
            return idx + 1, None
        if head_kind == "statement_head":
            span = STATEMENT_SCHEMA_REGISTRY.head_span(self.tokens, idx, self.next_non_newline_index)
            if span is not None:
                return span

        words = [token.value]
        end = idx + 1
        if head_kind in {"directive", "statement_head"}:
            next_idx = self.next_non_newline_index(end)
            while next_idx < self.length:
                next_token = self.tokens[next_idx]
                if next_token.type != TT.IDENT or next_token.value not in self.config.directive_secondary_words:
                    break
                # A qualified operand cannot extend the directive's keyword sequence.
                if next_idx+1 < self.length and self.tokens[next_idx+1].raw in {":", "::"}:
                    break
                if self.starts_assignment_at(next_idx) or self.starts_rule_check_at(next_idx, "top"):
                    break
                if next_idx != end and next_token.value in STMT_STARTS:
                    following = match_tokens(self.tokens, next_idx)
                    if following and following[0].kind == "statement":
                        current = match_tokens(self.tokens, idx)
                        if not current or current[1] <= next_idx:
                            break
                words.append(next_token.value)
                end = next_idx + 1
                next_idx = self.next_non_newline_index(end)
        return end, tuple(words)

    def _classify_boundary(self, end_idx, mode, stop_symbols, stop_preprocessors):
        # Describe the next significant token without extending the statement span.
        end_idx = self.next_non_newline_index(end_idx)
        token = self._token_at(end_idx)
        if token.type == TT.EOF:
            return ("eof", None)
        if token.type == TT.RULE_COMMENT:
            return ("rule_comment", None)
        if token.type == TT.PREPROCESSOR and token.value in stop_preprocessors:
            return ("stop_preprocessor", token.value)
        if token.type == TT.SYMBOL and token.value in stop_symbols:
            return ("stop_symbol", token.value)
        if token.type == TT.SYMBOL and token.value in {"}", "]", ")"}:
            return ("closing_delimiter", token.value)
        if (self.starts_same_line_statement_at(end_idx, mode) or self.starts_line_statement_at(end_idx)
                or self.starts_operation_at(end_idx)):
            value = token.value if token.type in (TT.IDENT, TT.PREPROCESSOR, TT.SYMBOL) else None
            return ("next_statement", value)
        return ("unknown", token.value if hasattr(token, "value") else None)

    def recovery_span(self, statement, consumed_end, stop_symbols, stop_preprocessors, limit=None):
        """Honor confirmed continuation tokens and hard boundaries in malformed groups."""
        end = max(statement.end, self.next_non_newline_index(consumed_end))
        if limit is not None:
            end = min(end, limit)
        if end == statement.end:
            return statement
        kind, value = self._classify_boundary(end, statement.mode, stop_symbols, stop_preprocessors)
        return replace(statement, end=end, boundary_kind=kind, boundary_value=value, continued_across_newline=True)

    def _continued_across_newline(self, statement_slice):
        for idx in range(statement_slice.start, statement_slice.end):
            token = self.tokens[idx]
            if token.type == TT.NEWLINE and self.continues_across_newline(idx):
                return True
        return False

    def statement_unit(self, start_idx, mode, stop_symbols=None, stop_preprocessors=None):
        cache_key = self._cache_key(start_idx, mode, stop_symbols, stop_preprocessors)
        cached = self._unit_cache.get(cache_key)
        if cached is not None:
            return cached
        stop_symbols = cache_key[2]
        stop_preprocessors = cache_key[3]
        statement_slice = self.statement_slice(
            start_idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )
        head_kind, head_value = self._classify_head(statement_slice.start, mode)
        parse_kind = self._classify_parse_kind(statement_slice, mode, head_kind)
        head_end, head_words = self._classify_head_span(statement_slice.start, head_kind)
        boundary_kind, boundary_value = self._classify_boundary(
            statement_slice.end,
            mode,
            stop_symbols,
            stop_preprocessors,
        )
        statement_unit = StatementUnit(
            mode=mode,
            parse_kind=parse_kind,
            start=statement_slice.start,
            end=statement_slice.end,
            head_kind=head_kind,
            head_value=head_value,
            head_end=head_end,
            head_words=head_words,
            leading_delimiter=self._leading_delimiter(statement_slice.start),
            boundary_kind=boundary_kind,
            boundary_value=boundary_value,
            continued_across_newline=self._continued_across_newline(statement_slice),
        )
        self._unit_cache[cache_key] = statement_unit
        return statement_unit

    def statement_cst_from_unit(self, statement_unit):
        head = None
        rule_check_header = None
        property_block_header = None
        if (
            statement_unit.head_kind in {"directive", "statement_head", "property_block", "preprocessor"}
            and statement_unit.head_words is not None
            and statement_unit.head_end is not None
        ):
            head = StatementHead(
                kind=statement_unit.head_kind,
                start=statement_unit.start,
                end=statement_unit.head_end,
                words=statement_unit.head_words,
            )
        if statement_unit.parse_kind == "rule_check":
            rule_check_header = self.scan_rule_check_header(statement_unit.start)
        if statement_unit.parse_kind == "property_block":
            property_block_header = self.scan_property_block_header(statement_unit.start)
        return StatementCst(
            mode=statement_unit.mode,
            parse_kind=statement_unit.parse_kind,
            start=statement_unit.start,
            end=statement_unit.end,
            head=head,
            rule_check_header=rule_check_header,
            property_block_header=property_block_header,
            leading_delimiter=statement_unit.leading_delimiter,
            boundary_kind=statement_unit.boundary_kind,
            boundary_value=statement_unit.boundary_value,
            continued_across_newline=statement_unit.continued_across_newline,
        )

    def statement_cst(self, start_idx, mode, stop_symbols=None, stop_preprocessors=None):
        cache_key = self._cache_key(start_idx, mode, stop_symbols, stop_preprocessors)
        cached = self._cst_cache.get(cache_key)
        if cached is not None:
            return cached
        statement_unit = self.statement_unit(
            start_idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )
        statement_cst = self.statement_cst_from_unit(statement_unit)
        self._cst_cache[cache_key] = statement_cst
        return statement_cst

    def next_statement_slice(self, idx, mode, stop_symbols=None, stop_preprocessors=None):
        stop_symbols = set(stop_symbols or ())
        stop_preprocessors = set(stop_preprocessors or ())
        idx = self.next_non_newline_index(idx)
        if idx >= self.length:
            return None
        token = self.tokens[idx]
        if token.type == TT.EOF:
            return None
        if token.type == TT.PREPROCESSOR and token.value in stop_preprocessors:
            return None
        if token.type == TT.SYMBOL and token.value in stop_symbols:
            return None
        return self.statement_slice(
            idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )

    def next_statement_unit(self, idx, mode, stop_symbols=None, stop_preprocessors=None):
        stop_symbols = set(stop_symbols or ())
        stop_preprocessors = set(stop_preprocessors or ())
        idx = self.next_non_newline_index(idx)
        if idx >= self.length:
            return None
        token = self.tokens[idx]
        if token.type == TT.EOF:
            return None
        if token.type == TT.PREPROCESSOR and token.value in stop_preprocessors:
            return None
        if token.type == TT.SYMBOL and token.value in stop_symbols:
            return None
        return self.statement_unit(
            idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )

    def next_statement_cst(self, idx, mode, stop_symbols=None, stop_preprocessors=None):
        statement_unit = self.next_statement_unit(
            idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )
        if statement_unit is None:
            return None
        return self.statement_cst_from_unit(statement_unit)

    def _build_clauses(self, statement):
        if self._clause_builder is None:
            from .cst_builder import ClauseCstBuilder
            self._clause_builder = ClauseCstBuilder(self.tokens, self.source_text)
        return self._clause_builder.build(statement)

    def statement_clause_cst(self, start_idx, mode, stop_symbols=None, stop_preprocessors=None):
        cache_key = self._cache_key(start_idx, mode, stop_symbols, stop_preprocessors)
        cached = self._clause_cst_cache.get(cache_key)
        if cached is not None:
            return cached
        statement_cst = self.statement_cst(
            start_idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )
        if statement_cst is None:
            return None
        clause_cst = self._build_clauses(statement_cst)
        self._clause_cst_cache[cache_key] = clause_cst
        return clause_cst

    def next_statement_clause_cst(self, idx, mode, stop_symbols=None, stop_preprocessors=None):
        statement_cst = self.next_statement_cst(
            idx,
            mode,
            stop_symbols=stop_symbols,
            stop_preprocessors=stop_preprocessors,
        )
        if statement_cst is None:
            return None
        return self._build_clauses(statement_cst)
