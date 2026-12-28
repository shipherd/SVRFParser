"""Bounded lookahead, recovery, and literal fields for clause-oriented grammars."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .modifiers import QuotedScalar
from .tokens import TokenType as TT


class ClauseFieldParserMixin:
    def _field_error(self, message, at=None, *, through_boundary=False):
        i = self._next_non_newline_index()
        token = self.tokens[i if at is None else at]
        while i < self.length:
            t = self.tokens[i]
            if (t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT} or t.type == TT.SYMBOL and t.value == "}"
                    or self._field_definition(i) or i and self.tokens[i-1].type == TT.NEWLINE and (
                        self._starts_line_statement_at(i) or self._segmenter.starts_operation_at(i))):
                break
            i += 1
        raise ParseError(message, token.line, token.col, token,
                         recovery_end=i if through_boundary else self.pos, recovery_limit=i)

    def _field_definition(self, i):
        return self._segmenter.starts_assignment_at(i) or self._segmenter.starts_rule_check_at(i, "top")

    def _take_field_token(self, kind, value):
        i = self._next_non_newline_index()
        token = self.tokens[i]
        if token.type != kind or token.value != value or kind == TT.IDENT and self._field_definition(i):
            return False
        self.pos = i + 1
        return True

    def _field_starts_statement(self, i):
        return (self._starts_line_statement_at(i) or self._segmenter.starts_operation_at(i)
                or match_tokens(self.tokens, i) is not None)

    def _literal_field(self, stop=None, *, path):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        path_start = path and t.type == TT.SYMBOL and t.value in {"$", "/", ".", "~", "\\", "%"}
        if not (t.type in {TT.STRING, TT.IDENT, TT.NUMBER} or path_start) or self._field_definition(i):
            return None
        end = i+1 if t.type == TT.STRING else self._compact_field_end(i, path=path)
        if t.type == TT.IDENT and end == i+1 and (t.value == stop or i != self.pos and self._field_starts_statement(i)):
            return None
        self.pos = end
        return QuotedScalar(t.value) if t.type == TT.STRING else "".join(t.raw for t in self.tokens[i:end])

    def _located_literal_field(self, *, path, required=None):
        i = self._next_non_newline_index()
        value = self._literal_field(path=path)
        if value is not None:
            return self._finish_node(ast.StringLiteral(str(value)), i)
        if required:
            self._field_error(required, i)
        return None
