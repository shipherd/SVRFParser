"""Parse PERC procedure selections without interpreting the referenced Tcl."""

from __future__ import annotations

from . import ast
from .name_syntax import scan_name_end
from .preprocessor_schema import CONDITIONAL_OPENERS
from .tokens import TokenType

TT = TokenType
_CLAUSE_WORDS = frozenset({"INIT", "PATTERN", "XFORM", "SELECT", "SELECTTYPE", "PARALLEL"})


class PercParserMixin:
    @staticmethod
    def _perc_select_header(branch):
        if len(branch) != 1 or not isinstance(branch[0], ast.PercLoad):
            return False
        items = branch[0].body
        end = len(items)
        if end and isinstance(items[-1], ast.Directive) and items[-1].keywords == ["PARALLEL"]:
            end -= 1
        return end > 0 and isinstance(items[end-1], ast.Directive) and items[end-1].keywords == ["SELECT"]

    def _perc_name_starts_at(self, index):
        token = self.tokens[index]
        if token.type == TT.SYMBOL:
            return token.value == "("
        if token.type not in {TT.IDENT, TT.STRING, TT.NUMBER}:
            return False
        if self._field_definition(index):
            return False
        if self.tokens[self._next_non_newline_index(index+1)].raw in {":", "::"}:
            return True
        if token.type == TT.IDENT and token.value in _CLAUSE_WORDS:
            return True
        return not (self._starts_line_statement_at(index) or self._segmenter.starts_operation_at(index))

    def _perc_conditional_is_continuation(self, index):
        depth = 0
        while index < len(self.tokens):
            index = self._next_non_newline_index(index)
            token = self.tokens[index]
            if token.type == TT.PREPROCESSOR:
                if token.value in CONDITIONAL_OPENERS:
                    depth += 1
                elif token.value == "#ENDIF":
                    depth -= 1
                    if depth == 0:
                        return True
                elif token.value != "#ELSE":
                    return False
                index += 1
                while self.tokens[index].type not in {TT.NEWLINE, TT.EOF}:
                    index += 1
                continue
            if token.type == TT.SYMBOL and token.value in {"(", ")"}:
                index += 1
                continue
            if not self._perc_name_starts_at(index):
                return False
            index = scan_name_end(self.tokens, index, len(self.tokens))
            if index is None:
                return False
        return False

    def _starts_perc_load_item(self, index):
        token = self.tokens[index]
        if token.type == TT.PREPROCESSOR:
            return token.value in CONDITIONAL_OPENERS and self._perc_conditional_is_continuation(index)
        return self._perc_name_starts_at(index)

    def _parse_perc_name(self):
        start = self.pos
        token = self._cur()
        value = self._parse_name(preserve_case=True)
        return self._finish_node(ast.StringLiteral(value=value, **self._loc(token)), start)

    def _parse_perc_load_item(self):
        token = self._cur()
        if token.type == TT.PREPROCESSOR:
            return self._parse_preprocessor("perc_load")
        if self._match(TT.SYMBOL, "("):
            items = []
            self._skip_newlines()
            while not self._at_symbol(")"):
                items.append(self._parse_perc_name())
                self._skip_newlines()
            self._expect(TT.SYMBOL, ")")
            return ast.PercGroup(items=items, **self._loc(token))
        if (token.type == TT.IDENT and token.value in _CLAUSE_WORDS
                and self.tokens[self._next_non_newline_index(self.pos+1)].raw not in {":", "::"}):
            keyword = self._advance().value
            keywords = [keyword]
            arguments = []
            if keyword in {"INIT", "PATTERN", "XFORM"}:
                i = self._next_non_newline_index()
                if keyword != "PATTERN" or self._perc_name_starts_at(i):
                    self.pos = i
                    arguments.append(self._parse_perc_name())
            elif keyword == "SELECTTYPE":
                self._skip_newlines()
                keywords.append(self._expect(TT.IDENT).value)
            return ast.Directive(keywords=keywords, arguments=arguments, **self._loc(token))
        return self._parse_perc_name()

    def _parse_perc_load(self):
        start = self._expect(TT.IDENT, "PERC")
        self._expect(TT.IDENT, "LOAD")
        function = self._parse_name()
        body = self._parse_sequence("perc_load", stop_preprocessors={"#ELSE", "#ENDIF"})
        return ast.PercLoad(function=function, body=body, **self._loc(start))
