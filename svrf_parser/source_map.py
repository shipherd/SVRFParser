"""Source provenance for text assembled from INCLUDE files."""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field, replace

from . import ast
from .lexer import Lexer
from .tokens import TokenType
from .tvf import TvfLiterals, is_tvf_script, tvf_prefix


def read_source_text(path):
    """Keep character offsets aligned with the decoded file, including CRLF."""
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as source:
        return source.read()


def _line_starts(text):
    return [0, *(match.end() for match in re.finditer(r"\r\n|\r|\n", text))]


@dataclass
class SourceFile:
    filename: str
    text: str
    line_starts: list = field(init=False)

    def __post_init__(self):
        self.line_starts = _line_starts(self.text)

    def position(self, offset):
        offset = min(max(0, offset), len(self.text))
        line_index = bisect_right(self.line_starts, offset) - 1
        return line_index + 1, offset - self.line_starts[line_index] + 1

    def line_text(self, line):
        end = self.line_starts[line] if line < len(self.line_starts) else len(self.text)
        return self.text[self.line_starts[line-1]:end].rstrip("\r\n")


@dataclass(frozen=True)
class SourceSegment:
    start: int
    end: int
    source: SourceFile
    source_start: int
    include_stack: tuple
    occurrence: int


class SourceMap:
    def __init__(self):
        self.segments = []
        self._starts = []
        self._pieces = []
        self._length = 0
        self.text = ""
        self._line_starts = [0]
        self._identity_source = None

    def append(self, text, source, source_start, include_stack, occurrence):
        if not text:
            return
        self.segments.append(SourceSegment(
            self._length, self._length + len(text), source,
            source_start, include_stack, occurrence,
        ))
        self._starts.append(self._length)
        self._pieces.append(text)
        self._length += len(text)

    def assembled_prefix(self):
        return "".join(self._pieces)

    def finish(self):
        self.text = "".join(self._pieces)
        self._pieces.clear()
        if len(self.segments) == 1:
            segment = self.segments[0]
            # A lone child or a suffix after a failed INCLUDE is not the root.
            if not segment.include_stack and not segment.source_start and self.text is segment.source.text:
                self._identity_source = segment.source
                self._line_starts = segment.source.line_starts
                return
        self._line_starts = _line_starts(self.text)

    def _locate(self, offset, *, endpoint=False):
        probe = offset - 1 if endpoint and offset > 0 else offset
        index = max(0, bisect_right(self._starts, probe) - 1)
        segment = self.segments[index]
        local_offset = segment.source_start + min(max(0, offset - segment.start), segment.end - segment.start)
        return segment, min(local_offset, len(segment.source.text))

    def _span(self, start, end, *, for_node=False):
        segment, source_start = self._locate(start)
        if end <= start:
            last_segment, source_end = segment, source_start
        else:
            last_segment, source_end = self._locate(end, endpoint=True)
        if segment.occurrence != last_segment.occurrence:
            # A single physical range cannot continue into a different inclusion.
            source_end = min(len(segment.source.text), segment.source_start + segment.end - segment.start)
        source_end = max(source_start, source_end)
        line, col = segment.source.position(source_start)
        end_line, end_col = segment.source.position(source_end)
        return {
            "filename": segment.source.filename,
            "line": line, "col": col, "end_line": end_line, "end_col": end_col,
            "start_offset": source_start, "end_offset": source_end,
            "include_stack": segment.include_stack,
            "snippet": (ast._span_text(segment.source.text, source_start, source_end) if for_node
                        else segment.source.text[source_start:source_end]),
        }

    def diagnostic(self, diagnostic):
        if not self.segments or diagnostic.line <= 0:
            return diagnostic
        start = diagnostic.start_offset
        end = diagnostic.end_offset
        if start == 0 and (diagnostic.line, diagnostic.col) != (1, 1):
            index = min(diagnostic.line - 1, len(self._line_starts) - 1)
            start = self._line_starts[index] + max(0, diagnostic.col - 1)
            end = max(start, end)
        span = self._span(start, end)
        # A lexical error highlights one character but still needs the containing line for context.
        if not span["snippet"] or diagnostic.code == "validation.lexer_error":
            segment, offset = self._locate(start)
            if offset < len(segment.source.text):
                span["snippet"] = segment.source.line_text(span["line"])
        return replace(diagnostic, **span)

    def remap_program(self, program, root_source):
        literal_maps = {}

        def remap(node):
            span = self._span(node.start_offset, node.end_offset, for_node=not isinstance(node, ast.EncryptedBlock))
            node.filename = span.pop("filename")
            node.include_stack = span.pop("include_stack")
            source_text = span.pop("snippet")
            if isinstance(node, ast.EncryptedBlock) and source_text != node.source_text:
                # Keep the original payload while its body reflects textual includes.
                source = self._locate(node.start_offset)[0].source
                original = source_text
                if is_tvf_script(source.text):
                    # Physical ranges can span Tcl commands between literals.
                    # Re-lex only the original logical SVRF, before expansion.
                    if source.filename not in literal_maps:
                        ranges = [(a, b) for kind, a, b in tvf_prefix(source.text) if kind == "literal"]
                        literal_maps[source.filename] = TvfLiterals(source.text, ranges)
                    literals = literal_maps[source.filename]
                    original = literals.text[literals.logical(span["start_offset"]):literals.logical(span["end_offset"])]
                tokens = Lexer(original, filename=node.filename).tokens()
                payload = next((token for token in tokens if token.type == TokenType.ENCRYPTED), None)
                node.content = payload.value if payload is not None else ""
            node.set_span(**span, source_text=source_text)
        # The parser already positioned every operand in an unchanged source.
        # Only the program itself must extend over leading and trailing trivia.
        if self.segments and (self._identity_source is not root_source or program.filename != root_source.filename):
            for node in program.walk():
                if node is program or not node.line:
                    continue
                remap(node)
                if isinstance(node, (ast.Connect, ast.Attach)):
                    for site in node._layer_sites:
                        remap(site)
                    if isinstance(node, ast.Connect) and node._via_site is not None:
                        remap(node._via_site)
                elif isinstance(node, ast.LayerDef) and node._member_sites:
                    for site in node._member_sites.values():
                        remap(site)
                elif isinstance(node, ast.TvfScript) and node._tail_site is not None:
                    remap(node._tail_site)
                elif isinstance(node, ast.LayerMap) and node._invalid_targets:
                    for site in node._invalid_targets.values():
                        remap(site)
                elif isinstance(node, ast.Group):
                    for site in node._field_sites:
                        remap(site)
                elif isinstance(node, ast.Device):
                    for site in node._layer_sites.values():
                        remap(site)
                    for arg, site in zip(node.cmacro_args, node._cmacro_sites):
                        if arg is not site:  # Expression arguments are visited by walk().
                            remap(site)
                elif isinstance(node, ast.Directive):
                    for site in node._argument_sites:
                        remap(site)
                elif isinstance(node, ast.DRCOp):
                    for value, site in zip(node.modifiers, node._modifier_sites):
                        if value is not site:
                            remap(site)
        end_line, end_col = root_source.position(len(root_source.text))
        program.set_span(1, 1, end_line, end_col, 0, len(root_source.text), root_source.text)
        program.filename = root_source.filename
