"""Source checks for named, global connectivity statements, independent of parser segmentation."""

from collections import Counter
from operator import attrgetter, itemgetter
from typing import NamedTuple


HEADS = {"CONNECT", "SCONNECT"}
OPTIONS = {"BY", "LINK", "ABUT"}
CONDITIONS = {"#IFDEF", "#IFNDEF", "#IFDEF_EXP"}
INFIX = {"AND", "OR", "XOR", "NOT", "NET"}
_COORDS = ("start_offset", "end_offset", "line", "col", "end_line", "end_col")
_PY_SITE, _C_SITE = attrgetter(*_COORDS), itemgetter(*_COORDS)


class SourceConnection(NamedTuple):
    fields: tuple
    layers: tuple
    via: tuple | None
    multiline: bool


def _span(first, last):
    return (first.offset, last.end_offset, first.line, first.col, last.end_line, last.end_col)


def next_word(tokens, i, T):
    while tokens[i].type == T.NEWLINE:
        i += 1
    return i


def _qualified(tokens, i, T):
    token = tokens[next_word(tokens, i+1, T)]
    return token.type == T.SYMBOL and token.value in {":", "::"}


def _name(tokens, i, T, literal):
    j = i
    bits = []
    while True:
        word = tokens[j]
        if word.type not in {T.IDENT, T.NUMBER, T.STRING}:
            return None, j
        bits.append(word.value if word.type == T.STRING else word.raw if literal else word.raw.upper())
        end = j+1
        j = next_word(tokens, end, T)
        if tokens[j].type != T.SYMBOL or tokens[j].value not in {":", "::"}:
            return "".join(bits), end
        bits.append(tokens[j].raw)
        j = next_word(tokens, j+1, T)


def source_connect(tokens, start, T, guards, commands):
    """Only count rows whose fields and end are independently recognizable."""
    soft = tokens[start].value == "SCONNECT"
    i = start+1
    layers, options, sites, via = [], {}, [], None
    while True:
        j = next_word(tokens, i, T)
        t = tokens[j]
        new_line = j != i
        if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.type == T.SYMBOL and t.value == "}":
            break
        if t.type not in {T.IDENT, T.NUMBER, T.STRING}:
            return None
        key = t.value if t.type == T.IDENT else None
        k = next_word(tokens, j+1, T)
        qualified = _qualified(tokens, j, T)
        if not qualified and (tokens[k].type == T.SYMBOL and tokens[k].value in {"=", "{"} or
                              key in HEADS or key == "LAYER" or key in commands and j != i and key not in OPTIONS):
            break
        if not qualified and key in OPTIONS:
            if key in options or key == "BY" and len(layers) < 2:
                return None
            if tokens[k].type == T.IDENT and not _qualified(tokens, k, T) and (
                    tokens[k].value in OPTIONS or k != j+1 and tokens[k].value in commands):
                return None
            if key == "ABUT":
                if tokens[k].type != T.IDENT or tokens[k].value != "ALSO":
                    return None
                options[key], i = True, k+1
                continue
            arg, i = _name(tokens, k, T, key == "LINK")
            if not arg:
                return None
            options[key] = arg
            if key == "BY":
                via = _span(tokens[k], tokens[i-1])
        else:
            arg, i = _name(tokens, j, T, False)
            if not arg:
                return None
            after = tokens[next_word(tokens, i, T)]
            if (after.type == T.SYMBOL and after.value in {"=", "{"} or
                    new_line and tokens[i].type == T.IDENT and tokens[i].value in INFIX):
                i = j
                while tokens[i-1].type == T.NEWLINE:
                    i -= 1
                break
            if options and (soft or set(options) != {"BY"}):
                return None
            layers.append(arg)
            sites.append(_span(t, tokens[i-1]))
    if not layers or ("BY" in options or soft) and len(layers)<2:
        return None
    last = tokens[i-1]
    fields = (soft, tuple(layers), options.get("BY"), options.get("LINK"), options.get("ABUT", False),
              last.end_offset, tuple(guards))
    return SourceConnection(fields, tuple(sites), via, last.end_line != tokens[start].line)


def update_guard(guards, token):
    tag = token.value
    if tag in CONDITIONS:
        guards.append((token.offset, tag, True))
    elif tag == "#ELSE" and guards:
        guards[-1] = (*guards[-1][:2], False)
    elif tag == "#ENDIF" and guards:
        guards.pop()


class ConnectComparison:
    """Inspect actual branch ownership, not just the source offsets of the leaves."""

    def __init__(self, expected):
        self.expected = expected
        self.matched = set()
        self.site_matches = {}

    def inspect(self, statement, native):
        tasks = [(statement, ())]
        while tasks:
            n, guards = tasks.pop()
            kind = n["type"] if native else type(n).__name__
            if kind not in {"Connect", "IfDef", "IfDefExp"}:
                continue
            get = n.get if native else lambda key: getattr(n, key)
            offset = get("span")["start_offset"] if native else n.start_offset
            if kind == "Connect":
                want = self.expected.get(offset)
                if want is not None:
                    end = get("span")["end_offset"] if native else n.end_offset
                    actual = (get("soft"), tuple(get("layers")), get("via_layer"), get("link_name"), get("abut_also"), end, guards)
                    if actual == want.fields:
                        self.matched.add(offset)
                    if native:
                        refs = n["field_spans"]
                        layers = map(_C_SITE, refs["layers"])
                        via = _C_SITE(refs["via_layer"]) if refs["via_layer"] else None
                    else:
                        layers = (_PY_SITE(n.layer_site(i)) for i in range(len(n.layers)))
                        via = _PY_SITE(n.via_site()) if n.via_layer is not None else None
                    self.site_matches[offset] = sum(a == b for a, b in zip(layers, want.layers)) + (via is not None and via == want.via)
                continue
            tag = "#IFDEF_EXP" if kind == "IfDefExp" else "#IFNDEF" if get("negated") else "#IFDEF"
            for field, side in (("else_body", False), ("then_body", True)):
                path = (*guards, (offset, tag, side))
                for child in reversed(get(field)):
                    if (child["type"] if native else type(child).__name__) in {"Connect", "IfDef", "IfDefExp"}:
                        tasks.append((child, path))

    def tally(self, prefix):
        expected = sum(len(e.layers) + (e.via is not None) for e in self.expected.values())
        sites = sum(self.site_matches.values())
        return Counter({prefix+"source_connections_matched": len(self.matched),
                        prefix+"unmatched_source_connections": len(self.expected)-len(self.matched),
                        prefix+"source_connection_operands_matched": sites,
                        prefix+"unmatched_source_connection_operands": expected-sites})
