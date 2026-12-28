"""Ordered layout net patterns and their case-insensitive list dependencies."""

from . import ast
from .exceptions import ParseError
from .layout_cell_lists import regex_suffix, valid_name
from .measurement_fields import next_field_infix
from .semantic_macros import guarded_cycle_sites
from .symbol_availability import Availability
from .tokens import TokenType as T

HEADS = {("LAYOUT", "NET", "LIST")}
_PREFIX = "semantic.net_list."


def _boundary(p, i):
    t = p.tokens[i]
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or p._field_starts_statement(i) or next_field_infix(p, i))


def _error(p, message, i):
    # Keep assignments and keywords inside malformed fields out of statement lookahead.
    j = i
    parens_checked = i
    while not _boundary(p, j):
        token = p.tokens[j]
        if token.raw == "(" and j >= parens_checked:
            depth = 1
            k = j + 1
            while depth:
                t = p.tokens[k]
                if t.type in {T.EOF, T.NEWLINE, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
                    break
                depth += (t.raw == "(") - (t.raw == ")")
                k += 1
            parens_checked = k
            if not depth:
                j = k - 1
        elif token.raw == "[":
            close = p._segmenter.closing_bracket(j)
            j += 1
            while j != close:
                t = p.tokens[j]
                if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}:
                    break
                if close is None and (t.type == T.NEWLINE or
                                      p._field_starts_statement(j) and not p._segmenter.starts_assignment_at(j)):
                    break
                j += 1
            if j != close:
                break
        elif token.type in {T.IDENT, T.NUMBER} or token.raw in {"!", "?", "/", "*"}:
            j = p._compact_field_end(j) - 1
        j += 1
        if p.tokens[j].type == T.NEWLINE:
            break
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=j, recovery_limit=j)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    while not _boundary(p, i := p._next_non_newline_index()):
        t = p.tokens[i]
        if t.type == T.STRING:
            value = ast.StringLiteral(t.value)
            p.pos = i + 1
        else:
            if t.type not in {T.IDENT, T.NUMBER} and not (args and t.raw in {"!", "?"}):
                _error(p, "Expected a literal net pattern" if args else "Expected a net list name", i)
            # The lexer can split a bare wildcard or exclusion into several tokens.
            end = p._compact_field_end(i)
            body = i + (t.raw == "!")
            if body + 1 == end and p.tokens[body].type == T.NUMBER:
                _error(p, "Quote numeric net names", i)
            reserved = {"/", "*", "&", "+", "-", "~", "$", "::"} if args else {"/", "*", "&"}
            if body == end or any(x.raw in reserved for x in p.tokens[i:end]):
                _error(p, "Quote this net pattern", i)
            value = ast.TraceName("".join(x.raw for x in p.tokens[i:end]))
            p.pos = end
        args.append(p._finish_node(value, i))
    if len(args) < 2:
        _error(p, "Expected a net pattern" if args else "Expected a net list name", i)
    return ast.Directive(words, args, **p._loc(start))


def _text(arg):
    return arg.name if isinstance(arg, ast.TraceName) else arg.value


def _pattern(v, arg, first):
    text = _text(arg)
    if not text or text == "!":
        v.error(_PREFIX + "pattern", "Expected a nonempty net pattern", arg)
        return None
    if first and text.startswith("!"):
        v.error(_PREFIX + "first_exclusive", "The first net pattern must be inclusive", arg)
    body = text.removeprefix("!")
    if body.startswith("&"):
        if valid_name(body[1:]):
            return body[1:].upper()
        v.error(_PREFIX + "list_reference", "Invalid referenced net list name", arg)
    elif body.startswith("/"):
        flags = regex_suffix(body)
        seen = set(flags)
        if (seen.difference("ebim") or len(seen) != len(flags)
                or {"e", "b"} <= seen or {"i", "m"} <= seen):
            v.error(_PREFIX + "regex_flags", "Invalid or incompatible net pattern regex flags", arg)
    return None


def validate(v, node, scope):
    site, *patterns = node.arguments
    name = _text(site)
    if not valid_name(name):
        v.error(_PREFIX + "name", "Invalid layout net list name", site)
        name = None
    refs = []
    for index, arg in enumerate(patterns):
        ref = _pattern(v, arg, index == 0)
        if ref is not None:
            refs.append((ref, arg))
    # Unexpanded macro bodies do not provide deck-level declarations.
    if not scope.lexical_owners:
        v._layout_net_lists.append((node, scope.branch_path, name, refs))


def finish(v):
    rows = v._layout_net_lists
    definitions = {}
    for node, path, name, _ in rows:
        if name is None:
            continue
        choices = definitions.setdefault(name.upper(), [])
        if any(v.symbol_table.paths_overlap(p, path) for p, _ in choices):
            v.error(_PREFIX + "duplicate", "Duplicate layout net list", node.arguments[0])
        choices.append((path, node))

    graph = {}
    for node, path, name, refs in rows:
        for ref, site in refs:
            choices = definitions.get(ref, ())
            status = v.symbol_table.cover((p for p, _ in choices), path)
            if status == Availability.CONDITIONAL:
                v.warning(_PREFIX + "conditional_net_list", "Net list exists on only some paths", site)
            elif status != Availability.DEFINITE:
                v.warning(_PREFIX + "unknown_net_list", "No matching LAYOUT NET LIST", site)
            if name is not None:
                graph.setdefault(node, []).extend((n, site, path | p) for p, n in choices
                                                   if v.symbol_table.paths_overlap(p, path))
    seen = set()
    for _, site in guarded_cycle_sites(graph, v.symbol_table):
        if site not in seen:
            v.error(_PREFIX + "cycle", "Circular layout net list reference", site)
            seen.add(site)
