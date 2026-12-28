"""Build clause-level CST from pre-classified statement spans."""

from __future__ import annotations

from dataclasses import replace

from .clause_cst import (
    DelimitedGroupClause,
    KeywordRunClause,
    ModifierClause,
    OpaqueEmbeddedLanguageChunk,
    OperandClause,
    ScalarClause,
    StatementClauseCst,
    TypedDeviceCst,
    TypedDirectiveCst,
)
from . import device_layers, layout_inputs, typed_directives, text_controls, virtual_connect
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .keywords import _CONNECT_OPTIONS
from .modifiers import QuotedScalar
from .name_syntax import name_from_span, scan_name_end
from .rule_groups import fields as group_fields
from .statement_cst import StatementCst
from .tokens import TokenType, verbatim_tokens

TT = TokenType


def _connect_option(tokens, i, end):
    if i >= end or tokens[i].type != TT.IDENT or tokens[i].value not in _CONNECT_OPTIONS:
        return None
    j = i+1
    while j < end and tokens[j].type == TT.NEWLINE:
        j += 1
    if j < end and tokens[j].type == TT.SYMBOL and tokens[j].value in {":", "::"}:
        return None
    return tokens[i].value

_OPEN_TO_CLOSE = {"(": ")", "[": "]", "{": "}"}
_SCALAR_SYMBOLS = frozenset({"+", "-", "*", "/", "%", "?", ":", ",", "."})
_GENERIC_MODIFIER_STARTERS = frozenset(
    {
        "BY",
        "CMACRO",
        "ELEMENT",
        "GOOD",
        "LAYER",
        "MASK",
        "NETLIST",
        "OPPOSITE",
        "PIN",
        "PORT",
        "PROPERTY",
        "WITH",
    }
)
_PARSE_KIND_MODIFIER_STARTERS = {
    "device": frozenset({"CMACRO", "ELEMENT", "LAYER", "NETLIST", "PIN", "PORT", "PROPERTY"}),
    "trace_property": frozenset({"PROPERTY"}),
}


class ClauseCstBuilder:
    def __init__(self, tokens, source_text=""):
        self.tokens = tokens
        self.length = len(tokens)
        self.source_text = source_text
        self._field_cursor = None

    def _cursor_at(self, start):
        if self._field_cursor is None:
            from .parser import Parser
            self._field_cursor = Parser(self.tokens, source_text=self.source_text)
        self._field_cursor.pos = start
        return self._field_cursor

    def _device_layer_statement(self, statement):
        if statement.mode == "property":
            return False
        i = statement.start
        if statement.parse_kind == "assignment":
            end = scan_name_end(self.tokens, i, statement.end)
            if end is None or end >= statement.end or self.tokens[end].raw != "=":
                return False
            i = self._next_non_newline_index(end + 1)
        elif statement.parse_kind != "expression_statement":
            return False
        return i < statement.end and device_layers.starts_at(self.tokens, i)

    def build(self, statement_cst: StatementCst) -> StatementClauseCst:
        typed = None
        parse_kind = self._parse_kind(statement_cst)
        if parse_kind == "device" or self._device_layer_statement(statement_cst):
            cursor = self._cursor_at(statement_cst.start)
            if parse_kind == "device":
                node = cursor._parse_device()
            elif parse_kind == "assignment":
                node = cursor._parse_assignment()
            else:
                node = cursor._parse_expression(context="layer")
            typed = cursor._finish_node(node, statement_cst.start)
        elif statement_cst.parse_kind == "directive" and statement_cst.head_words[:1] in (
                ("LAYOUT",), ("SOURCE",), ("VIRTUAL",), ("LVS",), ("TEXT",), ("PORT",), ("DRC",),
                ("PEX",), ("PERC",), ("HCELL",), ("DFM",)):
            hit = match_tokens(self.tokens, statement_cst.start)
            words = tuple(hit[0].name.split()) if hit else ()
            if hit and (words in virtual_connect.HEADS or hit[0].name == "VIRTUAL CONNECT REPORT MAXIMUM" or
                        words in layout_inputs.HEADS or words in text_controls.HEADS or typed_directives.typed(words) or
                        hit[0].name.startswith("LAYOUT PATH ") or words in layout_inputs.SYSTEMS):
                # Reuse the token stream and its indexes. Generic operand clauses fold
                # case and can end before a filename on a continuation line.
                cursor = self._cursor_at(statement_cst.start)
                typed = cursor._finish_node(cursor._parse_dictionary_directive(*hit), statement_cst.start)
        if typed is not None:
            statement_cst = replace(statement_cst, end=cursor.pos)
        header_clauses = list(self._build_header_clauses(statement_cst))
        body_start = self._body_start(statement_cst)
        body_end = self._body_end(statement_cst, body_start)

        if parse_kind == "group":
            entries = list(group_fields(self.tokens, body_start, body_end))
            if entries:
                values, spans = zip(*entries)
                body_clauses = (OperandClause(spans[0][0], spans[-1][1], values, spans),)
            else:
                body_clauses = ()
        elif parse_kind in {"connect", "sconnect"}:
            body_clauses = tuple(self._connect_clauses(body_start, body_end, soft=parse_kind == "sconnect"))
        elif parse_kind == "attach":
            body_clauses = tuple(self._attach_clauses(body_start, body_end))
        elif parse_kind in {"rule_check", "property_block"}:
            body_clauses = self._build_block_body_clauses(
                parse_kind,
                body_start,
                body_end,
            )
        else:
            body_clauses = tuple(
                self._build_clause_list(
                    body_start,
                    body_end,
                    modifier_starters=self._modifier_starters(statement_cst),
                )
            )

        if parse_kind == "directive":
            body_clauses = tuple(replace(c, source_text=verbatim_tokens(self.tokens,c.start,c.end,self.source_text))
                                 if isinstance(c,DelimitedGroupClause) and c.open_symbol == "[" else c
                                 for c in body_clauses)
        if typed is not None:
            cls = TypedDirectiveCst if parse_kind == "directive" else TypedDeviceCst
            return cls(statement_cst, tuple(header_clauses), tuple(body_clauses), typed)
        return StatementClauseCst(
            statement=statement_cst,
            header_clauses=tuple(header_clauses),
            body_clauses=tuple(body_clauses),
        )

    def _attach_clauses(self, start, end):
        i = self._next_non_newline_index(start)
        names, spans = [], []
        while i < end:
            following = scan_name_end(self.tokens, i, end)
            if following is None or len(names) == 2:
                t = self.tokens[i]
                raise ParseError("Expected two ATTACH layer operands", t.line, t.col, t)
            names.append(name_from_span(self.tokens, i, following))
            spans.append((i, following))
            i = following
        if names:
            yield OperandClause(start, end, tuple(names), tuple(spans))

    def _connect_clauses(self, start, end, *, soft):
        idx = self._next_non_newline_index(start)
        run_start, layers, spans = idx, [], []
        seen = set()
        count = 0
        while idx < end:
            token = self.tokens[idx]
            option = _connect_option(self.tokens, idx, end)
            if option:
                if option in seen:
                    raise ParseError("Duplicate connectivity option "+option, token.line, token.col, token)
                seen.add(option)
            elif seen and (soft or seen != {"BY"}):
                raise ParseError("Unexpected layer after connectivity option", token.line, token.col, token)
            if option and layers:
                yield OperandClause(run_start, idx, tuple(layers), tuple(spans))
                layers, spans = [], []
            argument = self._next_non_newline_index(idx + 1) if option else idx
            if option == "ABUT":
                if argument >= end or self.tokens[argument].type != TT.IDENT or self.tokens[argument].value != "ALSO":
                    raise ParseError("Expected ALSO after ABUT", token.line, token.col, token)
                yield ModifierClause(idx, argument + 1, ("ABUT", "ALSO"))
                idx = self._next_non_newline_index(argument + 1)
                continue
            following = scan_name_end(self.tokens, argument, end)
            if following is None or option and _connect_option(self.tokens, argument, end):
                bad = self.tokens[argument] if argument < end else token
                raise ParseError("Expected a name", bad.line, bad.col, bad)
            if option == "BY" and count < 2:
                raise ParseError("Expected at least two layers before BY", token.line, token.col, token)
            name = name_from_span(self.tokens, argument, following, preserve_case=option == "LINK")
            if not name:
                bad = self.tokens[argument]
                raise ParseError("Expected a nonempty connectivity name", bad.line, bad.col, bad)
            if option:
                yield ModifierClause(idx, following, (option, name))
            else:
                if not layers:
                    run_start = idx
                layers.append(name)
                spans.append((argument, following))
                count += 1
            idx = following
        if layers:
            yield OperandClause(run_start, idx, tuple(layers), tuple(spans))

    def _build_header_clauses(self, statement_cst):
        if statement_cst.head is not None:
            yield KeywordRunClause(
                start=statement_cst.head.start,
                end=statement_cst.head.end,
                words=statement_cst.head.words,
            )
        if statement_cst.rule_check_header is not None:
            yield OperandClause(
                start=statement_cst.start,
                end=statement_cst.rule_check_header.body_start,
                values=(statement_cst.rule_check_header.name,),
            )
        if statement_cst.property_block_header is not None:
            for name in statement_cst.property_block_header.properties:
                yield OperandClause(
                    start=statement_cst.start,
                    end=statement_cst.property_block_header.body_start,
                    values=(name,),
                )

    def _body_start(self, statement_cst):
        if statement_cst.rule_check_header is not None:
            return statement_cst.rule_check_header.body_start
        if statement_cst.property_block_header is not None:
            return statement_cst.property_block_header.body_start
        return statement_cst.body_start

    def _body_end(self, statement_cst, body_start):
        parse_kind = self._parse_kind(statement_cst)
        end = self._prev_non_newline_index(statement_cst.end - 1)
        if end < body_start:
            return body_start
        token = self.tokens[end]
        if (
            parse_kind in {"rule_check", "property_block"}
            and token.type == TT.SYMBOL
            and token.value in {"}", "]"}
        ):
            return end
        return statement_cst.end

    def _build_block_body_clauses(self, parse_kind, body_start, body_end):
        delimiter = "{" if parse_kind == "rule_check" else "["
        closing = _OPEN_TO_CLOSE[delimiter]
        inner = tuple(self._build_clause_list(body_start, body_end, modifier_starters=frozenset()))
        if not inner:
            return ()
        return (
            DelimitedGroupClause(
                start=body_start,
                end=body_end,
                open_symbol=delimiter,
                close_symbol=closing,
                clauses=inner,
            ),
        )

    def _modifier_starters(self, statement_cst):
        starters = set(_GENERIC_MODIFIER_STARTERS)
        head_value = statement_cst.head_value or ""
        starters.update(_PARSE_KIND_MODIFIER_STARTERS.get(self._parse_kind(statement_cst), ()))
        if head_value == "GROUP":
            return frozenset()
        if head_value in {"CMACRO", "FMACRO"}:
            return frozenset()
        return frozenset(starters)

    def _parse_kind(self, statement_cst):
        return StatementClauseCst(statement_cst, (), ()).parse_kind

    def _build_clause_list(self, start, end, modifier_starters):
        clauses = []
        idx = self._next_non_newline_index(start)
        while idx < end:
            token = self.tokens[idx]
            if token.type == TT.NEWLINE:
                idx += 1
                continue
            if token.type in {TT.RULE_COMMENT, TT.ENCRYPTED}:
                clauses.append(
                    OpaqueEmbeddedLanguageChunk(
                        start=idx,
                        end=idx + 1,
                        values=(token.value,),
                        reason="embedded" if token.type == TT.ENCRYPTED else "comment",
                    )
                )
                idx += 1
                continue
            if token.type == TT.SYMBOL and token.value in _OPEN_TO_CLOSE:
                clause, idx = self._build_delimited_group(idx, end)
                clauses.append(clause)
                continue
            if token.type in {TT.NUMBER, TT.STRING}:
                clause, idx = self._build_scalar_clause(idx, end)
                clauses.append(clause)
                continue
            clause, idx = self._build_run_clause(idx, end, modifier_starters)
            clauses.append(clause)
        return tuple(clauses)

    def _build_delimited_group(self, start, end):
        open_token = self.tokens[start]
        close_symbol = _OPEN_TO_CLOSE.get(open_token.value)
        idx = start + 1
        depth = 1
        while idx < end:
            token = self.tokens[idx]
            if token.type == TT.SYMBOL:
                if token.value == open_token.value:
                    depth += 1
                elif token.value == close_symbol:
                    depth -= 1
                    if depth == 0:
                        inner = tuple(self._build_clause_list(start + 1, idx, modifier_starters=frozenset()))
                        return (
                            DelimitedGroupClause(
                                start=start,
                                end=idx + 1,
                                open_symbol=open_token.value,
                                close_symbol=close_symbol,
                                clauses=inner,
                            ),
                            idx + 1,
                        )
            idx += 1
        inner = tuple(self._build_clause_list(start + 1, end, modifier_starters=frozenset()))
        return (
            DelimitedGroupClause(
                start=start,
                end=end,
                open_symbol=open_token.value,
                close_symbol=None,
                clauses=inner,
            ),
            end,
        )

    def _build_scalar_clause(self, start, end):
        values = []
        idx = start
        while idx < end:
            token = self.tokens[idx]
            if token.type == TT.NEWLINE:
                idx += 1
                continue
            if token.type in {TT.NUMBER, TT.STRING}:
                values.append(QuotedScalar(token.value) if token.type == TT.STRING else token.value)
                idx += 1
                continue
            if token.type == TT.SYMBOL and token.value in _SCALAR_SYMBOLS:
                values.append(token.value)
                idx += 1
                continue
            break
        return ScalarClause(start=start, end=idx, values=tuple(values)), idx

    def _build_run_clause(self, start, end, modifier_starters):
        values = []
        idx = start
        first_token = self.tokens[start]
        is_modifier = first_token.type in {TT.IDENT, TT.PREPROCESSOR} and first_token.value in modifier_starters
        while idx < end:
            token = self.tokens[idx]
            if token.type == TT.NEWLINE:
                idx += 1
                continue
            if token.type in {TT.RULE_COMMENT, TT.ENCRYPTED}:
                break
            if token.type == TT.SYMBOL and token.value in _OPEN_TO_CLOSE:
                break
            if token.type in {TT.NUMBER, TT.STRING}:
                if values:
                    break
                return self._build_scalar_clause(idx, end)
            if (
                values
                and token.type in {TT.IDENT, TT.PREPROCESSOR}
                and token.value in modifier_starters
            ):
                break
            values.append(token.value)
            idx += 1
        clause_type = ModifierClause if is_modifier else OperandClause
        return clause_type(start=start, end=idx, values=tuple(values)), idx

    def _next_non_newline_index(self, idx):
        while idx < self.length and self.tokens[idx].type == TT.NEWLINE:
            idx += 1
        return idx

    def _prev_non_newline_index(self, idx):
        while idx >= 0 and self.tokens[idx].type == TT.NEWLINE:
            idx -= 1
        return idx


def build_statement_clause_cst(tokens, statement_cst, source_text=""):
    return ClauseCstBuilder(tokens, source_text).build(statement_cst)
