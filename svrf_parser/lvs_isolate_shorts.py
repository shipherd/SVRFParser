"""Short isolation modes, output grouping and connectivity text filters."""

from . import ast
from .command_dictionary import NON_DRC_LAYOUT_FORMATS, layout_system_contract
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage, coverage_excluding
from .tokens import TokenType as T


HEADS = {("LVS", "ISOLATE", "SHORTS")}
_MODES = {"YES", "NO"}
_GROUPS = {"CELL", "HCELL", "LAYER"}
_OPTIONS = {"BY", "NO", "UNMERGED", "ACCUMULATE"}
_KEYS = _MODES | _GROUPS | _OPTIONS | {"ALSO", "CONTACTS", "PRIMARY", "ALL", "FLAT", "NAME"}


def _boundary(p, i):
    t = p.tokens[i]
    if t.raw == "(":
        end = atom_end(p, i)
        return end is not None and head(p, end, p._segmenter.config.infix_words)
    return (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}"
            or p._field_definition(i) or next_field_infix(p, i)
            or t.type == T.IDENT and p.tokens[i+1].raw not in {":", "::"} and p._field_starts_statement(i))


def _key(p, i, choices):
    return head(p, i, choices) and not next_field_infix(p, i)


def _group(p, i):
    if not _key(p, i, _GROUPS):
        return False
    if p.tokens[i].value == "CELL":
        return True
    # A missing BY argument can be followed by a layer declaration or HCELL mapping.
    j = p._next_non_newline_index(i+1)
    if p.tokens[j].type not in {T.IDENT, T.STRING}:
        return True
    end = atom_end(p, j)
    if end is None:
        return True
    k = p._next_non_newline_index(end)
    if p.tokens[i].value == "LAYER":
        if head(p, j, {"RESOLUTION"}) and p.tokens[k].type in {T.IDENT, T.STRING}:
            return False
        if _boundary(p, j):
            return True
        return not (head(p, j, {"MAP", "DIRECTORY"}) or p.tokens[k].type == T.NUMBER and not _boundary(p, k))
    return (head(p, j, _KEYS) or _boundary(p, j)
            or p.tokens[k].type not in {T.IDENT, T.STRING} or _boundary(p, k))


def _issue(p, i, message):
    end = i
    while not _boundary(p, end):
        if p.tokens[end].raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif head(p, end, {"BY"}):
            target = p._next_non_newline_index(end+1)
            if _group(p, target):
                end = target
        elif p.tokens[end].type in NAME_PART_TYPES or p.tokens[end].raw == "?":
            end = p._compact_field_end(end) - 1
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _output(p, args):
    seen = set()
    i = p._next_non_newline_index()
    while _key(p, i, _OPTIONS):
        key = slot = p.tokens[i].value
        end = i+1
        if key == "BY":
            j = p._next_non_newline_index(end)
            if not _group(p, j):
                _issue(p, j, "Expected CELL, HCELL or LAYER after BY")
            group = p.tokens[j].value
            slot = "LAYER" if group == "LAYER" else "CELL"
            key = "BY " + group
            end = j+1
            j = p._next_non_newline_index(end)
            if _key(p, j, {"ALSO"}):
                key += " ALSO"
                end = j+1
        elif key == "NO":
            j = p._next_non_newline_index(end)
            if not _key(p, j, {"CONTACTS"}):
                _issue(p, j, "Expected CONTACTS after NO")
            key, end = "NO CONTACTS", j+1
        if slot in seen:
            _issue(p, i, "Repeated or conflicting short isolation option")
        seen.add(slot)
        p.pos = end
        args.append(p._finish_node(ast.GeometryOption(key, []), i))
        i = p._next_non_newline_index()
    return i


def _filter(p, i):
    negated = p.tokens[i].raw == "!"
    j = p._next_non_newline_index(i+1) if negated else i
    if not _key(p, j, {"NAME"}):
        _issue(p, j, "Expected NAME in short isolation filter")
    p.pos = j+1
    names = []
    j = p._next_non_newline_index()
    while True:
        t = p.tokens[j]
        # A keyword at the start of a compact hierarchical name is literal.
        path = t.type == T.IDENT and p.tokens[j+1].raw == "/" and t.end_offset == p.tokens[j+1].offset
        if not path and (_boundary(p, j) or head(p, j, _KEYS)):
            break
        if t.type == T.STRING:
            p.pos = j+1
            name = ast.StringLiteral(t.value)
        elif t.type in {T.IDENT, T.NUMBER} or t.raw == "?":
            end = p._compact_field_end(j)
            if p.tokens[end-1].raw in {":", "::", "/"}:
                _issue(p, end-1, "Incomplete text name")
            if any(token.raw in {"*", "+", "~"} for token in p.tokens[j:end]):
                _issue(p, j, "Quote special characters in a text name")
            p.pos = end
            name = ast.TraceName("".join(token.raw for token in p.tokens[j:end]))
        else:
            _issue(p, j, "Expected a text name")
        names.append(p._finish_node(name, j))
        j = p._next_non_newline_index()
    if not names:
        _issue(p, j, "Expected a text name after NAME")
    return p._finish_node(ast.GeometryOption("!NAME" if negated else "NAME", names), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    i = p._next_non_newline_index()
    if not _key(p, i, _MODES):
        _issue(p, i, "Expected YES or NO in LVS ISOLATE SHORTS")
    mode = p.tokens[i].value
    p.pos = i+1
    args = [p._finish_node(ast.GeometryOption(mode, []), i)]
    if mode == "YES":
        i = _output(p, args)
        if _key(p, i, {"FLAT"}):
            p.pos = i+1
            args.append(p._finish_node(ast.GeometryOption("FLAT", []), i))
        elif _key(p, i, {"CELL"}):
            j = p._next_non_newline_index(i+1)
            if not _key(p, j, {"PRIMARY", "ALL"}):
                _issue(p, j, "Expected PRIMARY or ALL after CELL")
            p.pos = j+1
            args.append(p._finish_node(ast.GeometryOption("CELL " + p.tokens[j].value, []), i))
            i = p._next_non_newline_index()
            if p.tokens[i].raw in {"&&", "||"}:
                p.pos = i+1
                args.append(p._finish_node(ast.GeometryOption(p.tokens[i].raw, []), i))
                args.append(_filter(p, p._next_non_newline_index()))
    i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after LVS ISOLATE SHORTS")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        for name in option.arguments:
            yield "literal", name


def validate(v, node, scope):
    for _, name in fields(node):
        if isinstance(name, ast.StringLiteral) and not name.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty text name", name)
    if node.arguments[-1].kind == "FLAT" and any(a.kind == "ACCUMULATE" for a in node.arguments):
        v.error("semantic.directive.argument_shape", "FLAT conflicts with ACCUMULATE", node.arguments[-1])


def finish(v, statements):
    seen, nongeometric, other = set(), set(), set()
    enabled = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        if node.keywords[:2] == ["LAYOUT", "SYSTEM"]:
            values = node.keywords[2:] + node.arguments
            if certain and layout_system_contract(values) is None and values[0] in NON_DRC_LAYOUT_FORMATS:
                nongeometric.add(region)
            else:
                other.add(region)
        elif certain and tuple(node.keywords) in HEADS:
            level = coverage(seen, region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.lvs_isolate_shorts.duplicate", "Repeated LVS ISOLATE SHORTS", node)
            seen.add(region)
            if node.arguments[0].kind == "YES":
                enabled.append((node.arguments[0], region))
    for site, region in enabled:
        level = coverage_excluding(nongeometric, other, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.lvs_isolate_shorts.layout", "Short isolation requires a geometric layout", site)
