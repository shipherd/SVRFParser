"""Literal INCLUDE filenames, including embedded file and cell-list references."""

from .exceptions import ParseError
from .rule_groups import closed_string
from .tokens import TokenType as TT

EMBEDDED_INCLUDE_HEADS = frozenset({
    ("DRC", "RESULTS", "DATABASE"), ("DRC", "SUMMARY", "REPORT"),
    ("LAYOUT", "PATH"), ("LAYOUT", "PRIMARY"), ("SOURCE", "PATH"), ("SOURCE", "PRIMARY"),
    ("LAYOUT", "PATH2"), ("LAYOUT", "PRIMARY2"),
})


def parse_path(p):
    """Read one filename without resolving its substitutions."""
    tokens = p.tokens
    start = end = p.pos
    # The generic statement window can split a compact path at a keyword or
    # closing substitution brace. Only test for new statements between fields.
    while tokens[end].type not in (TT.EOF, TT.NEWLINE, TT.PREPROCESSOR, TT.RULE_COMMENT):
        if tokens[end].raw in {"{", "}", "]", ")"}:
            break
        if (end > start and tokens[end - 1].end_offset != tokens[end].offset
                and p._segmenter.starts_same_line_statement_at(end, "top")):
            break
        end = p._compact_field_end(end, path=True)

    def fail(message, token):
        stop = p._segmenter.next_non_newline_index(end)
        raise ParseError(message, token.line, token.col, token, recovery_end=stop, recovery_limit=stop)

    if start == end:
        return ""
    first = tokens[start]
    quoted = first.type == TT.STRING
    if quoted and not closed_string(first.raw):
        fail("Unterminated quoted INCLUDE filename", first)
    opening = None
    for i in range(start + 1, end):
        t = tokens[i]
        if quoted or t.type == TT.STRING or tokens[i - 1].end_offset != t.offset:
            fail("INCLUDE requires one filename", t)
        if t.raw == "{":
            opening = t
        elif t.raw == "}":
            if tokens[i - 1] is opening:
                fail("Empty INCLUDE substitution", opening)
            opening = None
    if opening is not None:
        fail("Unterminated INCLUDE substitution", opening)
    p.pos = end
    return first.value if quoted else "".join(t.raw for t in tokens[start:end])
