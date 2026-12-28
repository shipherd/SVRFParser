"""Ordered LVS power and ground net declarations."""

import re
from itertools import chain

from . import ast
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, matches_name
from .pex_slots import _prefix_operation
from .preprocessor_guards import compatible, configuration_rows, coverage, intersection
from .rule_groups import closed_string
from .tokens import TokenType as T


POWER = ("LVS", "POWER", "NAME")
GROUND = ("LVS", "GROUND", "NAME")
HEADS = {POWER, GROUND}
_SYSTEM = {"$PRECISION", "$PRECISION_N", "$PRECISION_D"}
_VARIABLE = "semantic.lvs_supplies.net_variable"
_EXPECTED = "Expected a supply net name"


def _name_end(p, i, *, stop_at_command=False):
    end = i + 1
    while True:
        prev, t = p.tokens[end-1], p.tokens[end]
        if t.raw in {":", "::"}:
            part = p.tokens[end+1]
            if part.type not in NAME_PART_TYPES and part.raw != "?":
                break
            if t.end_offset != part.offset:
                attached = prev.end_offset == t.offset
                # A spaced qualifier can still belong to a complete definition.
                if p._field_definition(end+1):
                    if attached:
                        break
                elif (attached or stop_at_command) and _statement(p, end+1):
                    break
            end += 2
        elif prev.end_offset != t.offset or prev.type == T.STRING:
            break
        # Wildcards and numeric prefixes can split one compact spelling into several tokens.
        elif t.raw in {"?", "."} or t.type in {T.IDENT, T.NUMBER}:
            end += 1
        else:
            break
    return end


def _statement(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i))


def _boundary(p, i):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}":
        return True
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    if t.type not in NAME_PART_TYPES:
        return False
    if p.tokens[i+1].raw in {":", "::"} and p.tokens[_name_end(p, i, stop_at_command=True)].raw in {":", "::"}:
        return False
    if p._field_definition(i) or _statement(p, i):
        return True
    if not next_field_infix(p, i):
        return False
    op = atom_end(p, i)
    if op < _name_end(p, i, stop_at_command=True):
        return False
    return _statement(p, p._next_non_newline_index(op+1)) or not _prefix_operation(p, op)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif p.tokens[end].raw == "(":
            end = (atom_end(p, end) or end+1) - 1
        elif p.tokens[end].type in NAME_PART_TYPES or p.tokens[end].raw == "?":
            end = _name_end(p, end, stop_at_command=True) - 1
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _name(p, i):
    t = p.tokens[i]
    if t.raw == "$":
        j = i+1
        if p.tokens[j].raw == "{":
            j += 1
        end = j+1 if j == i+1 else j+2
        if (p.tokens[j].type != T.IDENT or j != i+1 and p.tokens[j+1].raw != "}"
                or any(p.tokens[k-1].end_offset != p.tokens[k].offset for k in range(i+1, end))):
            _issue(p, i, _EXPECTED)
    elif t.type in NAME_PART_TYPES or t.raw == "?":
        end = _name_end(p, i, stop_at_command=True)
    else:
        _issue(p, i, _EXPECTED)
    if p.tokens[end].raw in {":", "::"}:
        _issue(p, end, "Incomplete qualified name")
    for j in range(i, end):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated name")
    p.pos = end
    if t.type == T.STRING and end == i+1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    return p._finish_node(ast.TraceName("".join(part.raw for part in p.tokens[i:end])), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    while not _boundary(p, i):
        args.append(_name(p, i))
        i = p._next_non_newline_index()
    if not args:
        _issue(p, i, _EXPECTED)
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for field in node.arguments:
        yield "literal", field


def _text(field):
    return field.value if isinstance(field, ast.StringLiteral) else field.name


def validate(v, node, scope):
    for field in node.arguments:
        name = _text(field)
        if not name:
            v.error("semantic.directive.invalid_value", "Expected a nonempty net name", field)
        elif ascii_name_key(name) in _SYSTEM:
            v.error(_VARIABLE, "Expected a string variable for the net name", field)


def _values(v, field, region, variables):
    name = _text(field)
    key = ascii_name_key(name)
    if not name or key in _SYSTEM:
        return
    bound = False
    invalid = set()
    for node, owner in variables.get(key, ()):
        use = intersection(region, owner)
        if use is None:
            continue
        bound = True
        if node.environment or any(isinstance(x, ast.Include) for x in node.values):
            continue
        strings = [x.value for x in node.values if isinstance(x, ast.StringLiteral)]
        if not all(strings) or any(
                isinstance(x, (ast.NumberLiteral, ast.UnaryOp, ast.BinaryOp, ast.FuncCall))
                or isinstance(x, ast.LayerRef) and ascii_name_key(x.name) in _SYSTEM
                for x in node.values):
            invalid.add(owner)
        elif len(strings) == len(node.values):
            for value in strings:
                yield value, use
    if invalid:
        (v.error if coverage(invalid, region) == 2 else v.warning)(
            _VARIABLE, "Expected nonempty string values for the net name", field)
    if not bound:
        yield name, region


def _overlaps(a, b):
    # Distinct patterns alone do not establish that any design net is shared.
    if ("?" in a) == ("?" in b):
        return a == b
    return matches_name(a, b, "?") if "?" in a else matches_name(b, a, "?")


def _conflict(name, key, region, other, cases):
    exact, patterns = other
    candidates = chain.from_iterable(exact.values()) if "?" in name else exact.get(key, ())
    for spelling, folded, owner in chain(candidates, patterns):
        if not _overlaps(key, folded) or not compatible(owner, region):
            continue
        if _overlaps(name, spelling) or coverage(cases, region, within=owner) < 2:
            return True
    return False


def finish(v, statements):
    cases, variables, rows = set(), {}, []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain:
            continue
        if isinstance(node, ast.VariableDef):
            variables.setdefault(ascii_name_key(node.name), []).append((node, region))
        elif isinstance(node, ast.Directive):
            words = tuple(node.keywords)
            if words in HEADS:
                for field in node.arguments:
                    rows.append((words == POWER, field, list(_values(v, field, region, variables))))
            elif words[:3] == ("LVS", "COMPARE", "CASE") and "STRICT" not in words:
                if any(x in {"NAMES", "YES"} for x in (words[3:] or node.arguments)):
                    cases.add(region)

    supplies = (({}, []), ({}, []))
    for power, field, values in rows:
        exact, patterns = supplies[power]
        conflict = False
        for name, region in values:
            # Each wildcard already consumes zero or more characters.
            if "??" in name:
                name = re.sub(r"\?{2,}", "?", name)
            key = ascii_name_key(name)
            conflict |= _conflict(name, key, region, supplies[not power], cases)
            entries = patterns if "?" in name else exact.setdefault(key, [])
            entries.append((name, key, region))
        if conflict:
            v.warning("semantic.lvs_supplies.conflict", "Net designated as both power and ground", field)
