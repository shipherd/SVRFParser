"""Opt-in source audits, independent of parsing and validation diagnostics."""

from . import ast
from .expression_heads import HEADS
from .lexer import Lexer
from .parser import Parser
from .source_map import SourceFile
from .tokens import TokenType as TT
from .tvf import TvfLiterals, is_tvf_script, tvf_prefix


_SPATIAL = {" ".join(words): words for words, kind in HEADS.items()
            if kind == "negative" and words != ("NOT", "ANGLE")}


def _split_in_gap(source, start, end, words, literals, physical):
    if literals is None:
        tokens = Lexer(source[start:end], _svrf_only=True).tokens()
        base = start
    else:
        # A TVF verbatim join inserts a logical newline, not necessarily
        # a physical one. Ignore Tcl between literals and restore positions.
        logical = literals.logical(start)
        tokens = Lexer(literals.text[logical:literals.logical(end)], _svrf_only=True).tokens()
        tokens = literals.map_tokens(tokens, physical, logical)
        base = 0
    head = [t for t in tokens if t.type not in (TT.NEWLINE, TT.EOF)]
    first = 0
    while first < len(head) and head[first].raw == "(":
        first += 1
    head = head[first:]
    if len(head) != len(words) or head[0].line == head[-1].line:
        return None
    if all(t.type == TT.IDENT and t.value == word for t, word in zip(head, words)):
        return base + head[0].offset, base + head[-1].end_offset
    return None


def split_keywords(source, program=None):
    """Return sorted half-open character spans of split negated spatial heads.

    Pass an optional Python AST parsed from the same source. Only BinaryOp
    nodes count, and only line breaks between actual keyword tokens matter.
    """
    if program is None:
        program = Parser(Lexer(source).tokens(), source_text=source).parse()
    literals = physical = None
    if is_tvf_script(source):
        ranges = [(a, b) for kind, a, b in tvf_prefix(source) if kind == "literal"]
        literals = TvfLiterals(source, ranges)
        physical = SourceFile("<input>", source)

    findings = set()
    for node in program.walk():
        if not isinstance(node, ast.BinaryOp) or node.op not in _SPATIAL:
            continue
        # The prefix precedes the left operand, the infix lies between them.
        left, right = node.left, node.right
        gaps = ((node.start_offset, left.start_offset, node.line, left.line),
                (left.end_offset, right.start_offset, left.end_line, right.line))
        for start, end, first_line, last_line in gaps:
            if first_line >= last_line or not 0 <= start < end <= len(source):
                continue
            span = _split_in_gap(source, start, end, _SPATIAL[node.op], literals, physical)
            if span is not None:
                findings.add(span)
                break
    return tuple(sorted(findings))
