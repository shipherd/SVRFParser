"""Differential and victim net selections for inductance extraction."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import argument, atom_end, head, next_field_infix, scalar_end
from .name_syntax import NAME_PART_TYPES, ascii_name_key, matches_name
from .preprocessor_guards import configuration_rows, coverage
from .scalar_values import constant_number, scoped_lookup
from .tokens import TokenType as T

PAIR = ("PEX", "INDUCTANCE", "DIFFERENTIAL", "PAIR")
VICTIM = ("PEX", "INDUCTANCE", "VICTIM")
PATH = (*VICTIM, "PATH")
HEADS = {PAIR, VICTIM, PATH}
_MODES = {"LAYOUTNAMES", "SOURCENAMES"}
_INVALID = "semantic.directive.invalid_value"


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _bad(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].type in NAME_PART_TYPES:
            while p.tokens[end+1].raw in {":", "::"} and p.tokens[end+2].type in NAME_PART_TYPES:
                end += 2
        end = p._next_non_newline_index(end + 1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _peek(p):
    i = p._next_non_newline_index()
    # A dangling qualifier must not turn the next row's assignment into a name.
    if p.tokens[i].type in NAME_PART_TYPES:
        j = i + 1
        while p.tokens[j].raw in {":", "::"}:
            if p.tokens[j+1].type not in NAME_PART_TYPES:
                _bad(p, j, "Expected a qualified name")
            j += 2
    return i


def _tag_boundary(p, i):
    # A tag can share a keyword with SOURCE PATH or PORT LAYER.
    if head(p, i, {"SOURCE", "PORT"}) and not next_field_infix(p, i):
        return match_tokens(p.tokens, i) is not None
    return _boundary(p, i)


def _name(p, label, *, pattern=False, tag=False):
    i = _peek(p)
    t = p.tokens[i]
    if head(p, i, _MODES) or (_tag_boundary(p, i) if tag else _boundary(p, i)):
        _bad(p, i, "Expected " + label)
    if pattern and t.raw == "?":
        end = i + 1
    elif t.type in NAME_PART_TYPES and not (tag and t.type == T.NUMBER):
        end = atom_end(p, i)
    else:
        end = None
    if end is None:
        _bad(p, i, "Expected " + label)
    if t.type == T.STRING and end == i + 1:
        p.pos = end
        return p._finish_node(ast.StringLiteral(t.value), i)
    if pattern:
        compact = p._compact_field_end(i)
        if any(tok.raw in {"/", "*", "+", "-", "$", "\\"} for tok in p.tokens[i:compact]):
            _bad(p, i, "Quote special characters in a victim net name")
        end = max(end, compact)
    p.pos = end
    text = "".join(tok.raw for tok in p.tokens[i:end] if tok.type != T.NEWLINE)
    return p._finish_node(ast.TraceName(text), i)


def _has_pin(p, i):
    # An isolated identifier can be a scalar radius; a quoted field cannot.
    if p.tokens[i].type == T.STRING:
        return True
    if p.tokens[i].type != T.IDENT:
        return False
    end = atom_end(p, i)
    if end is None:
        return False
    j = p._next_non_newline_index(end)
    return p.tokens[j].type in NAME_PART_TYPES and not _tag_boundary(p, j)


def _reserved(p, i):
    return p.tokens[i].type == T.STRING or head(p, i, _MODES) or _boundary(p, i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    # The longest dictionary match may include the first part of PATH::Net.
    if tuple(words) == PATH and (p.tokens[end].raw in {":", "::"} or p._field_definition(end-1)):
        words, end = words[:-1], end - 1
    p.pos = end
    kind = tuple(words)
    args = []
    i = _peek(p)
    if head(p, i, _MODES) and not _boundary(p, i):
        p.pos = i + 1
        args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, []), i))
    args.append(_name(p, "a net name", pattern=kind == VICTIM))
    if kind == PAIR:
        args.append(_name(p, "a second net name"))
    else:
        i = _peek(p)
        pairs = 2 if kind == PATH else int(not _boundary(p, i) and _has_pin(p, i))
        for _ in range(pairs):
            args.append(_name(p, "a pin name"))
            args.append(_name(p, "a pin tag", tag=True))
        i = _peek(p)
        if not _boundary(p, i):
            end = scalar_end(p, i, _reserved)
            if end is None or any(p.tokens[j].type in {T.IDENT, T.STRING} and
                                  p.tokens[j-1].raw not in {":", "::"} and _reserved(p, j)
                                  for j in range(i+1, end)):
                _bad(p, i, "Expected a numeric tube radius")
            args.append(argument(p, _MODES, " ".join(words), "a numeric tube radius", numeric=True))
    i = _peek(p)
    if not _boundary(p, i):
        _bad(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def _text(field):
    return field.name if isinstance(field, ast.TraceName) else field.value


def validate(v, node, scope):
    args = node.arguments
    if isinstance(args[0], ast.GeometryOption):
        args = args[1:]
    for i, field in enumerate(args):
        if isinstance(field, (ast.TraceName, ast.StringLiteral)):
            name = _text(field)
            if not name:
                v.error(_INVALID, "Expected a nonempty name or tag", field)
            elif i in (2, 4) and any("A" <= c <= "Z" for c in name):
                v.error(_INVALID, "Expected a lowercase pin tag", field)
            elif i == 1 and tuple(node.keywords) == PAIR and name == _text(args[0]):
                v.error(_INVALID, "Expected two distinct nets", field)
        else:
            v._validate_value(field, scope, context="scalar")
            lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
            radius = constant_number(field, lookup=lookup, on_error=v.error)
            if radius is not None and radius <= 0:
                v.error(_INVALID, "Expected a positive tube radius", field)


def finish(v, statements):
    paths, primaries, supplies, requests = set(), set(), {}, []
    patterns = ([], [])
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in HEADS:
            requests.append((node, region, certain))
        elif words == ("SOURCE", "PATH") and args:
            paths.add(region)
        elif words == ("SOURCE", "PRIMARY"):
            primaries.add(region)
        elif certain and words in {("PEX", "POWER"), ("PEX", "GROUND")} and args:
            first = args[0].kind if isinstance(args[0], ast.GeometryOption) else None
            if type(args[0]) is str:
                first = args[0]
            if first == "LAYER":
                continue
            source = first == "SOURCE"
            for arg in args[int(first in {"LAYOUT", "SOURCE"}):]:
                name = _text(arg) if isinstance(arg, (ast.TraceName, ast.StringLiteral)) else arg
                if isinstance(name, str) and name:
                    key = ascii_name_key(name)
                    if "?" in key:
                        patterns[source].append((key, region))
                    else:
                        supplies.setdefault((source, key), set()).add(region)

    for node, region, certain in requests:
        args = node.arguments
        mode = args[0] if isinstance(args[0], ast.GeometryOption) else None
        source = mode is not None and mode.kind == "SOURCENAMES"
        if source:
            level = min(coverage(paths, region), coverage(primaries, region))
            if level < 2:
                (v.error if certain and not level else v.warning)(
                    "semantic.pex.inductance_source", "SOURCENAMES requires SOURCE PATH and SOURCE PRIMARY", mode)
        if tuple(node.keywords) == PAIR:
            for net in args[-2:]:
                key = ascii_name_key(_text(net))
                if not key:
                    continue
                owners = set(supplies.get((source, key), ()))
                owners.update(r for pattern, r in patterns[source] if matches_name(pattern, key, "?"))
                if level := coverage(owners, region):
                    (v.error if certain and level == 2 else v.warning)(
                        "semantic.pex.inductance_supply", "A differential pair cannot include a supply net", net)
