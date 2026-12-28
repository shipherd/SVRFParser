"""Regex-based lexer for SVRF source files."""

from __future__ import annotations

import re

from .ascii_format import ascii_marker
from .bracket_syntax import litho_body_span, postprocess_span, thickness_span
from .exceptions import LexerError
from .keywords import _KEYWORD_ALIASES
from .tokens import Token, TokenType, number_value
from .tvf import is_tvf_script

TT = TokenType

_TOKEN_RE = re.compile(
    r"""
    (?P<WHITESPACE>[ \t\f]+)
  | (?P<NEWLINE>\r\n|\r|\n)
  | (?P<LINECOMMENT>//[^\r\n]*)
  | (?P<BLOCKCOMMENT>/\*.*?\*/)
  | (?P<PREPROCESSOR>\#[A-Za-z_][A-Za-z0-9_]*)
  | (?P<OPERATOR>==|!=|<=|>=|\|\||&&|::)
  | (?P<NUMBER>(?!\d+(?:[A-DF-Za-df-z_]|[Ee](?![+\-]?\d)))(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+\-]?\d+)?)(?![A-Za-z_.])
  | (?P<SYMBOL>[{}\[\](),=<>+\-*/^%?:$~@!;.])
  | (?P<IDENT>(?:[A-Za-z_]|\d+\.*[A-Za-z_])[A-Za-z0-9_.]*\??)
  | (?P<MISMATCH>.)
    """,
    re.VERBOSE | re.DOTALL,
)

# A backtracked numeric prefix may be part of a name. Require something
# other than digits, periods and exponent markers before treating it as one.
_NUMERIC_NAME = re.compile(r"[0-9]+(?:\.+[0-9]*)?(?:[Ee][0-9]*)?[A-DF-Za-df-z_][A-Za-z0-9_.]*\??")

_ESCAPE_MAP = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "\\": "\\",
    '"': '"',
    "'": "'",
}

_REST_OF_LINE = re.compile(r"[^\r\n]*")
_ENDCRYPT = re.compile(r"#ENDCRYPT(?![A-Z0-9_])", re.IGNORECASE | re.ASCII)
_TVF_HEADER = re.compile(r"""TVF\s+FUNCTION\s+(?:(?:EDGE|ERROR)\s+)?(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s\[\]{}]+)\s*(\[)\s*/\*""", re.I | re.ASCII)


def tvf_body_span(text, start, end):
    header = _TVF_HEADER.match(text, start, end)
    if header is None:
        return None
    close = text.find("*/", header.end(), end)
    if close >= 0:
        close += 2
        while close < end and text[close].isspace():
            close += 1
        if close < end and text[close] == "]":
            return header.start(1), close + 1
    return header.start(1), None


_STRING_SPECIAL = {'"': re.compile(r'["\\\r\n]'), "'": re.compile(r"['\\\r\n]")}


def _text_attribute(tokens):
    # LAYOUT PROPERTY TEXT requires a number; retain its trailing-field span.
    previous = (t for t in reversed(tokens) if t.type != TT.NEWLINE)
    token = next(previous, None)
    if token and token.raw in {"+", "-"}:
        token = next(previous, None)
    for word in ("TEXT", "PROPERTY", "LAYOUT"):
        if not token or token.type != TT.IDENT or token.value != word:
            return False
        token = next(previous, None)
    return True


def _fault_separator(tokens):
    # A single '&' is not a general SVRF operator. Look back over the
    # first (possibly qualified) layer of EXCLUDE FAULTS BETWEEN.
    previous = (t for t in reversed(tokens) if t.type != TT.NEWLINE)
    token = next(previous, None)
    while token and token.type in {TT.IDENT, TT.NUMBER, TT.STRING}:
        token = next(previous, None)
        if not token or token.raw not in {":", "::"}:
            break
        token = next(previous, None)
    for word in ("BETWEEN", "FAULTS", "EXCLUDE"):
        if not token or token.type != TT.IDENT or token.value != word:
            return False
        token = next(previous, None)
    return True


def encrypted_payload_end(text, start):
    """Return the start of the closing directive's indentation, or EOF."""
    for marker in _ENDCRYPT.finditer(text, start):
        pos = marker.start()
        while pos > start and text[pos - 1] in " \t":
            pos -= 1
        if pos == start or text[pos - 1] in "\r\n":
            return pos
    return len(text)


class Lexer:
    """Tokenizer for SVRF source text."""

    def __init__(self, text, filename="<input>", *, recover_invalid=False, _svrf_only=False):
        self.text = text or ""
        self.filename = filename
        self._recover_invalid = recover_invalid
        self.length = len(self.text)
        self.pos = 0
        self.line = 1
        self.col = 1
        self._tokens = []
        if not _svrf_only and is_tvf_script(self.text):
            self._advance(self.text)
            self._append_token(TT.TVF_SCRIPT, self.text, 1, 1, 0)
            self._append_token(TT.EOF, "", self.line, self.col, self.pos)
        else:
            self._tokenize()

    def tokens(self):
        return self._tokens

    def _tokenize(self):
        body = None
        eq_open = eq_end = 0
        ascii_depth, template = 0, None
        while self.pos < self.length:
            ch = self.text[self.pos]
            if template and self.pos == template[0]:
                offset, end = template
                if end is None:
                    raise LexerError("Unterminated ASCII format template", self.line, self.col, width=1)
                line, col = self.line, self.col
                raw = self.text[offset:end]
                self._advance(raw)
                self._append_token(TT.FORMAT_TEXT, raw, line, col, offset, raw=raw)
                template = None
                continue
            if body and self.pos == body[0]:
                offset, end, kind = body
                if end is None:
                    raise LexerError("Unterminated TVF function block", self.line, self.col)
                line, col = self.line, self.col
                raw = self.text[offset:end]
                self._advance(raw)
                self._append_token(kind, raw, line, col, offset, raw=raw)
                body = None
                continue
            if ch in ('"', "'"):
                self._scan_string(ch)
                continue

            match = _TOKEN_RE.match(self.text, self.pos)
            if match is None:
                raise LexerError("Unable to match token", self.line, self.col)

            kind = match.lastgroup
            if (kind == "MISMATCH" or kind == "NUMBER" and match.end() < self.length
                    and self.text[match.end()].isdigit()):
                name = _NUMERIC_NAME.match(self.text, self.pos)
                if name and (kind == "MISMATCH" or not _text_attribute(self._tokens)):
                    match, kind = name, "IDENT"
            lexeme = match.group(0)
            line = self.line
            col = self.col
            start_offset = self.pos

            if kind == "BLOCKCOMMENT":
                self._advance(lexeme)
                continue

            self.pos = match.end()
            if eq_open < start_offset < eq_end:
                if kind == "MISMATCH" and lexeme in {"&", "|"}:
                    kind = "SYMBOL"
                elif kind == "SYMBOL" and lexeme in {"<", ">"} and self.text.startswith(lexeme, self.pos):
                    kind, lexeme = "OPERATOR", lexeme * 2
                    self.pos += 1
            elif lexeme == "&" and _fault_separator(self._tokens):
                kind = "SYMBOL"
            if kind == "NEWLINE":
                self.line += 1
                self.col = 1
                self._append_token(
                    TT.NEWLINE,
                    "\n",
                    line,
                    col,
                    start_offset,
                    raw=lexeme,
                )
                continue

            self.col += self.pos - start_offset
            if kind in ("WHITESPACE", "LINECOMMENT"):
                continue

            if kind == "PREPROCESSOR":
                value = lexeme.upper()
                self._append_token(
                    TT.PREPROCESSOR,
                    value,
                    line,
                    col,
                    start_offset,
                    raw=lexeme,
                )
                if value in {"#ENCRYPT", "#DECRYPT"}:
                    self._scan_encrypted_payload()
                continue

            if kind == "OPERATOR":
                self._append_token(TT.SYMBOL, lexeme, line, col, start_offset)
                continue

            if kind == "SYMBOL":
                if ascii_depth and lexeme in {"{", "}"}:
                    ascii_depth, _ = ascii_marker(self.text, lexeme, start_offset, self.length, ascii_depth)
                if lexeme == "@":
                    self._scan_rule_comment(line, col, start_offset)
                else:
                    self._append_token(TT.SYMBOL, lexeme, line, col, start_offset)
                continue

            if kind == "NUMBER":
                value = number_value(lexeme)
                self._append_token(
                    TT.NUMBER,
                    value,
                    line,
                    col,
                    start_offset,
                    raw=lexeme,
                )
                continue

            if kind == "IDENT":
                if eq_open < start_offset < eq_end and lexeme.endswith("?"):
                    lexeme = lexeme[:-1]
                    self.pos -= 1
                    self.col -= 1
                value = lexeme.upper()
                if value == "PEX" and start_offset >= eq_end:
                    extent = thickness_span(self.text, start_offset, self.length)
                    if extent and extent[1] is not None:
                        eq_open, eq_end = extent
                    elif (not start_offset or self.text[start_offset - 1] != ":") and (
                            command := postprocess_span(self.text, start_offset, self.length)):
                        # Keep the brackets as normal tokens, including for empty-command errors.
                        a, b = command[0] + 1, command[1] - 1
                        while a < b and self.text[a] in " \t\f\r\n":
                            a += 1
                        while b > a and self.text[b - 1] in " \t\f\r\n":
                            b -= 1
                        if a < b:
                            body = (a, b, TT.SHELL_TEXT)
                if value == "DFM" or ascii_depth and value in {"FORMAT", "END"}:
                    ascii_depth, template = ascii_marker(self.text, value, start_offset, self.length, ascii_depth)
                if value == "TVF" and (span := tvf_body_span(self.text, start_offset, self.length)):
                    body = (*span, TT.TVF_BODY)
                if value == "LITHO" and (span := litho_body_span(self.text, start_offset, self.length)):
                    # Leave unclosed bodies to statement recovery at the next definition.
                    if span[1] is not None:
                        body = (*span, TT.LITHO_BODY)
                value = _KEYWORD_ALIASES.get(value, value)
                self._append_token(
                    TT.IDENT,
                    value,
                    line,
                    col,
                    start_offset,
                    raw=lexeme,
                )
                continue

            if self._recover_invalid:
                self._append_token(TT.INVALID, lexeme, line, col, start_offset)
                continue
            raise LexerError(
                f"Unexpected character {lexeme!r}",
                line,
                col,
                width=len(lexeme),
            )

        self._tokens.append(
            Token(
                TT.EOF,
                "",
                self.line,
                self.col,
                self.line,
                self.col,
                self.pos,
                self.pos,
                raw="",
            )
        )

    def _append_token(self, type_, value, line, col, start_offset, raw=None):
        self._tokens.append(
            Token(
                type_,
                value,
                line,
                col,
                self.line,
                self.col,
                start_offset,
                self.pos,
                raw=raw,
            )
        )

    def _advance(self, lexeme):
        length = len(lexeme)
        self.pos += length
        last_break = max(lexeme.rfind("\r"), lexeme.rfind("\n"))
        if last_break < 0:
            self.col += length
            return
        self.line += lexeme.count("\n")
        if "\r" in lexeme:
            self.line += lexeme.count("\r") - lexeme.count("\r\n")
        self.col = length - last_break

    def _scan_string(self, quote):
        line = self.line
        col = self.col
        start_offset = self.pos
        cursor = start_offset + 1
        parts = []
        continuation = None
        special = _STRING_SPECIAL[quote]
        while match := special.search(self.text, cursor):
            end = match.start()
            parts.append(self.text[cursor:end])
            ch = match[0]
            if ch == quote:
                end += 1
                continuation = None
                break
            if ch != "\\":
                break
            if end + 1 == self.length:
                parts.append("\\")
                end += 1
                break
            escaped = self.text[end + 1]
            cursor = end + 2
            if escaped in "\r\n":
                if continuation is None:
                    continuation = end + 1, len(parts)
                parts.append("\n")
                if escaped == "\r" and self.text.startswith("\n", cursor):
                    cursor += 1
            else:
                parts.append(_ESCAPE_MAP.get(escaped, escaped))
        else:
            parts.append(self.text[cursor:])
            end = self.length
        if continuation is not None:
            # An unterminated continuation must not hide the next statement.
            end, keep = continuation
            parts[keep:] = ["\\"]
        raw = self.text[start_offset:end]
        self._advance(raw)
        self._append_token(TT.STRING, "".join(parts), line, col, start_offset, raw=raw)

    def _scan_rule_comment(self, line, col, start_offset):
        match = _REST_OF_LINE.match(self.text, self.pos)
        text = match.group().lstrip(" \t").rstrip()
        self.col += match.end() - self.pos
        self.pos = match.end()
        self._tokens.append(
            Token(
                TT.RULE_COMMENT,
                text,
                line,
                col,
                self.line,
                self.col,
                start_offset,
                self.pos,
                raw=text,
            )
        )

    def _scan_encrypted_payload(self):
        end = encrypted_payload_end(self.text, self.pos)
        if self.pos == end:
            return
        if self.text.startswith("\r\n", self.pos):
            self._advance("\r\n")
        elif self.text[self.pos] in "\r\n":
            self._advance(self.text[self.pos])

        # Only the newline adjoining each directive belongs to the wrapper.
        body_end = end
        if end < self.length:
            if self.text.endswith("\r\n", self.pos, end):
                body_end -= 2
            elif self.text.endswith(("\r", "\n"), self.pos, end):
                body_end -= 1
        payload = self.text[self.pos:body_end]
        start_line = self.line
        start_col = self.col
        start_offset = self.pos
        if payload:
            self._advance(payload)
            self._append_token(
                TT.ENCRYPTED, payload, start_line, start_col, start_offset, raw=payload,
            )
        if body_end < end:
            self._advance(self.text[body_end:end])
