"""Inductance extraction mode and optional net selection."""

from . import ast, pex_inductance_freq, rectangles
from .drc_print import _postfix
from .exceptions import ParseError
from .lexer import Lexer
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, matches_name
from .pex_net_selectors import INCLUDE, _net_boundary
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .rule_groups import closed_string
from .tokens import TokenType as T


MODE = ("PEX", "INDUCTANCE", "MODE")
HEADS = {MODE}
_NAMES = {"LAYOUTNAMES", "SOURCENAMES"}
_SCOPE = {"TOPLEVEL", "RECURSIVE"}


def _qualified_end(p, i):
    end = i + 1
    while p.tokens[end].raw in {":", "::"} and p.tokens[end+1].type in NAME_PART_TYPES:
        end += 2
    return end


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        end = _qualified_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            return False
        if (p._field_definition(i) or next_field_infix(p, i)
                or t.type == T.IDENT and end == i+1 and p._field_starts_statement(i)):
            return True
    elif t.raw == "(":
        end = atom_end(p, i)
        if end is None:
            return False
        if head(p, end, p._segmenter.config.infix_words):
            return True
    else:
        return t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
    return _postfix(p, end) or head(p, end, {"RECTANGLE"}) and rectangles.postfix(p, end+1)


def _quoted_boundary(p, i, required):
    # Only in an open NETS list can a quoted operand belong to this directive
    # instead of the next operation. The first net wins single-input ambiguities.
    if p.tokens[i+1].raw not in {":", "::"} and next_field_infix(p, i):
        return not required and _net_boundary(p, i, wrap=False)
    return _boundary(p, i)


def _bad(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            end = (atom_end(p, end) or end+1) - 1
        elif p.tokens[end].type in NAME_PART_TYPES:
            end = _qualified_end(p, end) - 1
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _option(p, args, choices):
    i = p._next_non_newline_index()
    if not head(p, i, choices) or args and _boundary(p, i):
        return False
    p.pos = i + 1
    args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    return True


def parse(p, words, end) -> ast.Directive:
    # The longest dictionary match may end inside a qualified net name.
    if p.tokens[end].raw in {":", "::"} or p._field_definition(end-1):
        return pex_inductance_freq.parse(p, words[:-1], end-1)
    start = p._cur()
    p.pos = end
    args = []
    if not _option(p, args, {"LOOP", "PEEC"}):
        _bad(p, p._next_non_newline_index(), "Expected LOOP or PEEC")
    # A worked PEEC form puts LAYOUTNAMES immediately before NETS.
    prefix = args[0].kind == "PEEC" and _option(p, args, {"LAYOUTNAMES"})
    if _option(p, args, {"NETS"}):
        if not prefix:
            _option(p, args, _NAMES)
        _option(p, args, _SCOPE)
        start_names = len(args)
        while True:
            i = p._next_non_newline_index()
            t = p.tokens[i]
            if t.type != T.STRING or _quoted_boundary(p, i, len(args) == start_names):
                break
            if not closed_string(t.raw) or p.tokens[i+1].raw in {":", "::"}:
                _bad(p, i, "Expected a fully quoted net name")
            p.pos = i + 1
            args.append(p._finish_node(ast.StringLiteral(t.value), i))
        if len(args) == start_names:
            _bad(p, i, "Expected a quoted net name after NETS")
    elif prefix:
        _bad(p, p._next_non_newline_index(), "Expected NETS after LAYOUTNAMES")
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _bad(p, i, "Unexpected field after PEX INDUCTANCE MODE")
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for field in node.arguments:
        if isinstance(field, ast.StringLiteral) and not field.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty net name", field)


def _extract_control(args):
    if args[0] == "FILE":
        return bool(args[1].value)
    # Only an extraction section selects nets. Ignore comments and quoted labels.
    previous = None
    for token in Lexer(args[0].text).tokens():
        if token.type != T.NEWLINE:
            if previous == "EXTRACT_CONTROL" and token.raw == "{":
                return True
            previous = token.raw
    return False


def finish(v, statements):
    controls, includes, requests = set(), set(), []
    allowed, patterns = {}, {}
    unknown = {True: set(), False: set()}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == MODE:
            requests.append((args, region, certain))
        elif words == ("PEX", "XACT", "CONTROL") and certain and _extract_control(args):
            controls.add(region)
        elif words == INCLUDE:
            if certain:
                includes.add(region)
            source = recursive = False
            for field in args:
                if isinstance(field, ast.GeometryOption):
                    source |= field.kind == "SOURCENAMES"
                    recursive |= field.kind == "RECURSIVE"
                    continue
                name = ascii_name_key(field.name if isinstance(field, ast.TraceName) else field.value)
                # Comparing names from different databases needs an external map.
                unknown[not source].add(region)
                path, sep, leaf = name.rpartition("/")
                if not name or "?" in path or recursive and "/" in name:
                    unknown[source].add(region)
                elif "?" in leaf:
                    patterns.setdefault((source, None if recursive else path + sep), []).append((leaf, region))
                else:
                    allowed.setdefault((source, recursive, name), set()).add(region)

    for args, region, certain in requests:
        if len(args) == 1 and args[0].kind == "PEEC":
            level = coverage(controls, region)
            if level < 2:
                (v.error if certain and not level else v.warning)(
                    "semantic.pex.inductance_selection", "PEEC requires NETS or XACT extraction control", args[0])
        elif includes:
            source = any(isinstance(a, ast.GeometryOption) and a.kind == "SOURCENAMES" for a in args)
            for field in args:
                if not isinstance(field, ast.StringLiteral) or not field.value or "?" in field.value:
                    continue
                name = ascii_name_key(field.value)
                path, sep, leaf = name.rpartition("/")
                matches = unknown[source].copy()
                matches.update(allowed.get((source, False, name), ()))
                matches.update(allowed.get((source, True, leaf), ()))
                for prefix in (path + sep, None):
                    matches.update(r for pattern, r in patterns.get((source, prefix), ())
                                   if matches_name(pattern, leaf, "?"))
                level = coverage_excluding(includes, matches, region)
                if level:
                    (v.error if certain and level == 2 else v.warning)(
                        "semantic.pex.inductance_include", "Net is outside PEX EXTRACT INCLUDE", field)
