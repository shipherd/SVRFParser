"""Expand INCLUDE text before parsing aggregate validation input."""

from __future__ import annotations

import os
import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from . import ast
from .ascii_format import ascii_marker
from .bracket_syntax import (
    _PART, _WORDS, _gap, extract_include_offset, litho_body_span, postprocess_span, thickness_opening,
)
from .exceptions import LexerError, ParseError
from .tvf import TvfLiterals, is_tvf_script, tvf_prefix
from .lexer import Lexer, encrypted_payload_end, tvf_body_span
from .include_syntax import EMBEDDED_INCLUDE_HEADS
from .parser import Parser
from .preprocessor_schema import CONDITIONAL_OPENERS, pragma_arguments
from .rule_groups import closed_string
from .source_map import SourceFile, SourceMap, read_source_text
from .tokens import TokenType
from .validation_common import (
    ParsedDocument,
    expand_env_vars,
    is_pathlike_filename,
    line_snippet,
    make_diagnostic,
    with_include_stack,
)
from .diagnostics import SEVERITY_ERROR


def _error_message(exc):
    # Exception coordinates belong to the aggregate stream or an INCLUDE
    # argument. Only the diagnostic's structured location is physical.
    if isinstance(exc, LexerError):
        return exc.message
    if isinstance(exc, ParseError):
        return str(exc).removeprefix(f"L{exc.line}:{exc.col}: ")
    return str(exc)


def _lexical_diagnostic(exc, text, filename):
    source = SourceFile(filename, text)
    start = min(len(text), source.line_starts[min(max(exc.line-1, 0), len(source.line_starts)-1)] + max(exc.col-1, 0))
    end = min(len(text), start + exc.width)
    end_line, end_col = source.position(end)
    return make_diagnostic(SEVERITY_ERROR, "validation.lexer_error", f"Lexer error: {_error_message(exc)}", filename=filename,
                           line=exc.line, col=exc.col, end_line=end_line, end_col=end_col,
                           start_offset=start, end_offset=end, snippet=text[start:end])


def parse_document(text, filename, strict=False):
    if not text or not text.strip():
        return None, [
            make_diagnostic(
                SEVERITY_ERROR,
                "validation.empty_input",
                "File is empty or contains only whitespace",
                filename=filename,
                line=1, col=1,
            )
        ]

    try:
        lexer = Lexer(text, filename=filename)
        tokens = lexer.tokens()
    except LexerError as exc:
        return None, [_lexical_diagnostic(exc, text, filename)]
    except Exception as exc:  # pragma: no cover - defensive
        return None, [
            make_diagnostic(
                SEVERITY_ERROR,
                "validation.lexer_error",
                f"Lexer error: {exc}",
                filename=filename,
                line=getattr(exc, "line", 0),
                col=getattr(exc, "col", 0),
                snippet=line_snippet(text, getattr(exc, "line", 0)),
            )
        ]

    try:
        parser = Parser(
            tokens,
            filename=filename,
            source_text=text,
            strict=strict,
        )
        program = parser.parse()
    except LexerError as exc:
        return None, [_lexical_diagnostic(exc, text, filename)]
    except ParseError as exc:
        from .exceptions import NestingLimitError

        token = exc.token
        if isinstance(exc, NestingLimitError):
            return None, [make_diagnostic(
                SEVERITY_ERROR, exc.code, exc.message, filename=filename,
                line=exc.line, col=exc.col, start_offset=token.offset, end_offset=token.offset,
            )]
        return None, [
            make_diagnostic(
                SEVERITY_ERROR,
                "validation.parse_error",
                f"Parse error: {_error_message(exc)}",
                filename=filename,
                line=exc.line, col=exc.col,
                end_line=token.end_line if token else exc.line,
                end_col=token.end_col if token else exc.col,
                start_offset=token.offset if token else 0,
                end_offset=token.end_offset if token else 0,
                snippet=line_snippet(text, exc.line),
            )
        ]
    except Exception as exc:  # pragma: no cover - defensive
        return None, [
            make_diagnostic(
                SEVERITY_ERROR,
                "validation.unexpected_parse_error",
                f"Unexpected error during parsing: {exc}",
                filename=filename,
            )
        ]

    return (
        ParsedDocument(
            filename=filename,
            text=text,
            program=program,
            warnings=parser.warnings,
        ),
        [],
    )


def resolve_include_path(include_node, current_filename, run_directory=None, defaults=None):
    raw = include_node.path
    if not raw:
        return None, []

    def invalid_path(reason):
        return None, [make_diagnostic(
            SEVERITY_ERROR, "validation.include.invalid_path", f"Invalid include path: {reason}",
            filename=current_filename, line=include_node.line, col=include_node.col,
            end_line=include_node.end_line, end_col=include_node.end_col,
            start_offset=include_node.start_offset, end_offset=include_node.end_offset,
            snippet=include_node.source_text,
        )]

    if "\x00" in raw:
        return invalid_path("embedded null character")
    expanded = expand_env_vars(raw, defaults)
    if "\x00" in expanded:
        return invalid_path("embedded null character")
    if "$" in expanded:
        return None, [
            make_diagnostic(
                SEVERITY_ERROR,
                "validation.include.unresolved_variable",
                f"Could not resolve include path variable in {raw}",
                filename=current_filename,
                line=include_node.line,
                col=include_node.col,
                end_line=include_node.end_line,
                end_col=include_node.end_col,
                start_offset=include_node.start_offset,
                end_offset=include_node.end_offset,
                snippet=include_node.source_text,
            )
        ]

    base_dir = Path(run_directory) if run_directory is not None else Path.cwd()
    candidate = Path(expanded)
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    try:
        resolved = candidate.resolve(strict=False)
        exists = resolved.is_file()
    except (OSError, ValueError) as exc:
        return invalid_path(exc)
    if not exists:
        return None, [
            make_diagnostic(
                SEVERITY_ERROR,
                "validation.include.missing_file",
                f"Included file not found: {resolved}",
                filename=current_filename,
                line=include_node.line,
                col=include_node.col,
                end_line=include_node.end_line,
                end_col=include_node.end_col,
                start_offset=include_node.start_offset,
                end_offset=include_node.end_offset,
                snippet=include_node.source_text,
            )
        ]
    return str(resolved), []


_INDENT = r"[ \t\f]*"
_LINE_START = r"(?:^|(?<=\r))" + _INDENT
_HEAD = r"(?P<head>#?INCLUDE|#PRAGMA|#IFDEF_EXP|#IFN?DEF|#ELSE|#ENDIF)\b"
_ARGS = r"(?P<args>[^\r\n]*)(?:\r\n|[\r\n]|$)"
_EVENT = _LINE_START + _HEAD
_FLAGS = re.IGNORECASE | re.MULTILINE | re.ASCII
_POSSIBLE_EVENT = re.compile(_EVENT, _FLAGS)
_INCLUDE_OR_PRAGMA = re.compile(_LINE_START + r"(?:#?INCLUDE|#PRAGMA)\b", _FLAGS)
_INCLUDE_LINE = re.compile(_LINE_START + r"(?P<head>#?INCLUDE)\b" + _ARGS, _FLAGS)
_LITERAL_EVENT = re.compile(_INDENT + _HEAD + _ARGS, _FLAGS)
_BARE_PATH = re.compile(r"""(?:[^\s'"{}/]|/(?![*/])|(?<=\$)\{[^\s'"{}/]+\})+""")
_HEAD_LENGTHS = {head[0]: len(head) for head in EMBEDDED_INCLUDE_HEADS}
_HEAD_LENGTHS["VARIABLE"] = 2
_OWNER = r"(?:^|(?<=\r)|(?<=\*/))[ \t\f]*(?P<owner>" + "|".join(sorted(_HEAD_LENGTHS)) + r")(?![\w.?])"
_COMMENT_EVENT = re.compile(_INCLUDE_LINE.pattern + "|" + _OWNER, _FLAGS)
_SOURCE_EVENT_PATTERN = (
    _EVENT + _ARGS
    + r"|(?P<crypt>#(?:ENCRYPT|DECRYPT))\b"
    + r"|(?P<tvf>\bTVF\b)"
    + r"|(?P<litho>(?<![\w.:])LITHO(?![\w.?]))"
    + r"|(?P<pex>(?<![\w.:])PEX(?![\w.?]))"
    + "|" + _OWNER
    + r"|(?P<bracket>[\[\]])"
    + r"""|//[^\r\n]*|@[^\r\n]*|(?P<comment>/\*[\s\S]*?(?:\*/|\Z))"""
    + r"""|"(?:[^"\\\r\n]|\\(?:\r\n|[\s\S]))*"?|'(?:[^'\\\r\n]|\\(?:\r\n|[\s\S]))*'?"""
)
_SOURCE_EVENT = re.compile(_SOURCE_EVENT_PATTERN, _FLAGS)
_ASCII_EVENT = re.compile(_SOURCE_EVENT_PATTERN + r"|(?P<ascii>(?<![\w.])(?:DFM|FORMAT|END)(?![\w.?])|[{}])", _FLAGS)
_ASCII_WORD = re.compile(r"\bASCII\b", _FLAGS)
_PEX_WORD = re.compile(r"\bPEX\b", _FLAGS)


def _embedded_argument(text, match, end):
    """Locate only the first argument, without consuming intervening comment events."""
    owner = match["owner"].upper()
    words = [owner]
    i = _gap(text, match.end(), end)
    for _ in range(1, _HEAD_LENGTHS[owner]):
        part = _PART.match(text, i, end)
        if not part:
            return None
        words.append(part[0].upper())
        i = _gap(text, part.end(), end)
    if owner == "VARIABLE":
        while i < end and text[i] == ":":
            i = _gap(text, i + (2 if text.startswith("::", i, end) else 1), end)
            if not (part := _PART.match(text, i, end)):
                return None
            i = _gap(text, part.end(), end)
        return i
    return i if tuple(words) in EMBEDDED_INCLUDE_HEADS else None


def _postprocess_open(text, start, end):
    """The normal shell span only reports complete commands."""
    for word in ("NETLIST", "POSTPROCESS"):
        part = _WORDS[word].match(text, _gap(text, start, end), end)
        if not part:
            return False
        start = part.end()
    return text.startswith("[", _gap(text, start, end), end)


def _source_events(source, start, end, include_in_block_comments, environment, plain_here):
    if start or not is_tvf_script(source.text):
        yield from _svrf_events(source, start, end, include_in_block_comments, environment, plain_here, None)
        return

    ranges = []
    for kind, begin, stop in tvf_prefix(source.text[:end]):
        if kind != "literal":
            break
        ranges.append((begin, stop))
    tvf = TvfLiterals(source.text, ranges)
    for event, commented in _svrf_events(source, 0, len(tvf.text), include_in_block_comments,
                                         environment, plain_here, tvf):
        # Rebind the logical line to its literal. A synthetic newline must
        # never consume the closing brace or any intervening Tcl text.
        index = bisect_right(tvf.starts, event.start()) - 1
        begin, stop = tvf.ranges[index]
        offset = begin + event.start() - tvf.starts[index]
        yield _LITERAL_EVENT.match(source.text, offset, stop), commented


def _svrf_events(source, start, end, include_in_block_comments, environment, plain_here, tvf):
    text = tvf.text if tvf else source.text
    if (not _POSSIBLE_EVENT.search(text, start, end) and not environment.equation_depth
            and not _PEX_WORD.search(text, start, end)):
        return
    ascii_depth = 0
    eq_open = None
    extract_include = None
    embedded_arg = None
    events = _ASCII_EVENT if _ASCII_WORD.search(text, start, end) else _SOURCE_EVENT
    while match := events.search(text, start, end):
        start = match.end()
        if match.group("tvf") or match.group("litho"):
            bounds = tvf_body_span if match.group("tvf") else litho_body_span
            span = bounds(text, match.start(), end)
            if span:
                start = span[1] or end
        elif match.group("pex"):
            if not environment.equation_depth:
                extract_include = extract_include_offset(text, match.start(), end)
                if (opening := thickness_opening(text, match.start(), end)) is not None:
                    eq_open = opening
                elif span := postprocess_span(text, match.start(), end):
                    start = span[1]
                elif tvf and _postprocess_open(text, match.end(), end):
                    return
        elif match.group("owner"):
            if not environment.equation_depth and (embedded_arg is None or match.start() >= embedded_arg):
                embedded_arg = _embedded_argument(text, match, end)
        elif match.group("bracket"):
            if match[0] == "[" and (match.start() == eq_open or environment.equation_depth):
                environment.equation_depth += 1
            elif match[0] == "]" and environment.equation_depth:
                environment.equation_depth -= 1
        elif events is _ASCII_EVENT and match.group("ascii"):
            ascii_depth, span = ascii_marker(text, match.group("ascii").upper(), match.start(), end, ascii_depth)
            if span:
                start = span[1] or end
        elif match.group("crypt"):
            close = min(end, encrypted_payload_end(text, start))
            if tvf and close == end:
                return
            # A parent parse of just the first literal cannot prove a split payload.
            offset = tvf.physical(match.start()) if tvf else match.start()
            contiguous = not tvf or tvf.physical(close) - offset == close - match.start()
            if (_INCLUDE_OR_PRAGMA.search(text, start, close)
                    and (Parser.parse_plaintext_payload(text[start:close], source.filename)
                         or (contiguous and plain_here(offset)))):
                yield from _svrf_events(source, start, close, include_in_block_comments, environment, plain_here, tvf)
            start = close
        elif match.start("comment") >= 0 and include_in_block_comments:
            # Calibre expands standalone INCLUDE lines before removing block comments.
            comment_arg = None
            for event in _COMMENT_EVENT.finditer(text, match.start(), match.end()):
                if event["owner"]:
                    comment_arg = _embedded_argument(text, event, match.end())
                elif event.start("head") != comment_arg or event["head"].startswith("#"):
                    yield event, True
        elif match.group("head"):
            if (match.start("head") == extract_include or
                    (match.start("head") == embedded_arg and match["head"].upper() == "INCLUDE")):
                start = match.end("head")
                continue
            if (environment.equation_depth and match.group("head").upper() == "INCLUDE"
                    and match.group("args").lstrip().startswith(("=", "("))):
                start = match.end("head")
                continue
            yield match, False
            # A replaced line cannot start a continued string in the following source.
            if match["head"].upper() not in {"INCLUDE", "#INCLUDE"}:
                start = match.end("head")


class _IncludeEnvironment:
    """Defaults live in expanded source order, never in the process environment."""

    def __init__(self):
        self.defaults = {}
        self.branches = []
        self.equation_depth = 0

    def observe(self, head, args):
        if head in CONDITIONAL_OPENERS:
            self.branches.append((self.defaults.copy(), None))
        elif head == "#ELSE" and self.branches:
            original, _ = self.branches[-1]
            self.branches[-1] = (original, self.defaults)
            self.defaults = original.copy()
        elif head == "#ENDIF" and self.branches:
            original, other = self.branches.pop()
            other = original if other is None else other
            self.defaults = {k: v for k, v in self.defaults.items() if other.get(k) == v}
        elif head == "#PRAGMA":
            try:
                tokens = Lexer(args).tokens()
            except LexerError:
                return
            if any(t.type == TokenType.STRING and not closed_string(t.raw) for t in tokens):
                return
            parts = pragma_arguments(tokens)
            if (len(parts) == 3 and parts[0].upper() in {"ENV", "DEFENV"}
                    and "\x00" not in parts[1] and "$" not in parts[2]):
                kind, name, value = parts
                actual = os.environ.get(name)
                if actual is None or (kind.upper() == "DEFENV" and not actual):
                    self.defaults[name] = value


def _include_events(source, environment, include_in_block_comments, commented, plain_here):
    state = _IncludeEnvironment() if commented else environment
    for match, in_comment in _source_events(source, 0, len(source.text), include_in_block_comments, state, plain_here):
        head = match.group("head").upper()
        if head not in {"INCLUDE", "#INCLUDE"}:
            if not commented:
                environment.observe(head, match.group("args"))
        else:
            yield match, commented or in_comment


def _include_node(source, match):
    argument = match.group("args")
    argument = argument[_gap(argument, 0, len(argument)):]
    if argument.startswith(('"', "'")):
        tokens = Lexer(argument).tokens()
        if len(tokens) != 2 or tokens[0].type != TokenType.STRING or not closed_string(tokens[0].raw):
            raise ValueError("INCLUDE requires one quoted filename")
        path = tokens[0].value
    else:
        bare = _BARE_PATH.match(argument)
        if not bare or _gap(argument, bare.end(), len(argument)) != len(argument):
            raise ValueError("INCLUDE requires one filename on its own line")
        path = bare[0]
    if not path:
        raise ValueError("INCLUDE path is empty")
    start = match.start("head")
    line, col = source.position(start)
    end_line, end_col = source.position(match.end())
    return ast.Include(
        path=path, preprocessor=match.group("head").startswith("#"),
        filename=source.filename, line=line, col=col, end_line=end_line, end_col=end_col,
        start_offset=start, end_offset=match.end(), source_text=match.group(),
    )


@dataclass
class IncludeExpansion:
    source_map: SourceMap
    sources: dict
    diagnostics: list


def expand_includes(text, filename, *, run_directory=None, follow_includes=True, include_in_block_comments=True):
    """Insert standalone includes iteratively, including syntax fragments."""
    root = SourceFile(filename, text)
    sources = {filename: root}
    source_map = SourceMap()
    diagnostics = []
    if not follow_includes or (not is_tvf_script(text) and not _INCLUDE_LINE.search(text)):
        source_map.append(text, root, 0, (), 1)
        source_map.finish()
        return IncludeExpansion(source_map, sources, diagnostics)

    run_directory = Path(run_directory).resolve() if run_directory is not None else Path.cwd()
    occurrence = 0
    environment = _IncludeEnvironment()

    # Only ancestors are cycles. A later include of the same file still
    # expands in its own source and preprocessor context.
    active = set()
    identities = {}

    def identity(path):
        if path not in identities:
            key = path
            try:
                info = os.stat(path)
            except OSError:
                pass  # A named in-memory root need not exist on disk.
            else:
                if info.st_ino:
                    key = (info.st_dev, info.st_ino)
            identities[path] = key
        return identities[path]

    def frame(source, include_stack, key, commented=False):
        nonlocal occurrence
        occurrence += 1
        active.add(key)
        current = {"source": source, "cursor": 0, "include_stack": include_stack, "key": key,
                   "occurrence": occurrence}
        proof_cursor, offsets = None, set()

        def plain_here(offset):
            nonlocal proof_cursor, offsets
            cursor = current["cursor"]
            if proof_cursor != cursor:
                # Only inspect already read text. The same fragment can occur in
                # different scopes, and earlier includes may have opened a macro.
                prefix = source_map.assembled_prefix()
                pieces = [prefix]
                for index in range(len(pending)-1, -1, -1):
                    f = pending[index]
                    text = f["source"].text
                    pieces.append(text[f["cursor"]:])
                    if index and not text.endswith(("\r", "\n")):
                        pieces.append("\n")
                snapshot = "".join(pieces)
                try:
                    tokens = Lexer(snapshot, filename=filename).tokens()
                    tree = Parser(tokens, filename, snapshot).parse()
                    offsets = {n.start_offset-len(prefix)+cursor for n in tree.walk()
                               if isinstance(n, ast.EncryptedBlock) and n.parse_status == "plaintext"}
                except (LexerError, ParseError, ValueError, RecursionError):
                    offsets = set()
                proof_cursor = cursor
            return offset in offsets

        current["events"] = _include_events(source, environment, include_in_block_comments, commented, plain_here)
        return current

    root_key = identity(Path(filename).resolve()) if is_pathlike_filename(filename) else None
    pending = [frame(root, (), root_key)]
    while pending:
        current = pending[-1]
        source = current["source"]
        match, commented = next(current["events"], (None, False))
        end = match.start() if match is not None else len(source.text)
        source_map.append(
            source.text[current["cursor"]:end], source, current["cursor"],
            current["include_stack"], current["occurrence"],
        )
        if match is None:
            if len(pending) > 1 and not source.text.endswith(("\r", "\n")):
                source_map.append("\n", source, len(source.text), current["include_stack"], current["occurrence"])
            active.remove(current["key"])
            pending.pop()
            continue
        current["cursor"] = match.end()
        try:
            include = _include_node(source, match)
        except (ValueError, LexerError, ParseError) as exc:
            start = match.start("head")
            line, col = source.position(start)
            end_line, end_col = source.position(match.end())
            diagnostics.append(make_diagnostic(
                SEVERITY_ERROR, "validation.include.invalid_syntax", _error_message(exc), filename=source.filename,
                line=line, col=col, end_line=end_line, end_col=end_col, start_offset=start, end_offset=match.end(),
                snippet=match.group(), include_stack=current["include_stack"],
            ))
            continue
        resolved, include_diags = resolve_include_path(include, source.filename, run_directory, environment.defaults)
        diagnostics.extend(with_include_stack(diag, current["include_stack"]) for diag in include_diags)
        if not resolved:
            continue
        key = identity(Path(resolved))
        if key in active:
            diagnostics.append(make_diagnostic(
                SEVERITY_ERROR, "validation.include.cycle", f"Include cycle detected for {resolved}",
                filename=source.filename, line=include.line, col=include.col,
                end_line=include.end_line, end_col=include.end_col,
                start_offset=include.start_offset, end_offset=include.end_offset,
                snippet=include.source_text, include_stack=current["include_stack"],
            ))
            continue
        child_stack = (*current["include_stack"], source.filename)
        child = sources.get(resolved)
        if child is None:
            try:
                child = SourceFile(resolved, read_source_text(resolved))
            except OSError as exc:
                diagnostics.append(make_diagnostic(
                    SEVERITY_ERROR, "validation.read_error", f"Cannot read file: {exc}",
                    filename=resolved, include_stack=child_stack,
                ))
                continue
            sources[resolved] = child
        pending.append(frame(child, child_stack, key, commented))
    source_map.finish()
    return IncludeExpansion(source_map, sources, diagnostics)
