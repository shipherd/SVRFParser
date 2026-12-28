"""Ordered net-name preferences for LVS FILTER SHORT."""

from . import ast, lvs_supplies
from .command_dictionary import match_selector_command
from .exceptions import ParseError
from .layout_input_layers import _prefix_operation
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key
from .preprocessor_guards import configuration_rows, coverage, intersection
from .rule_groups import closed_string
from .tokens import TokenType as T

HEADS = {("LVS", "PREFER", "NETS")}
_SIDES = ("LAYOUT", "SOURCE")
_KEYS = {"FILTER", *_SIDES}
_VARIABLE = "semantic.lvs_prefer.net_variable"


def _boundary(p, i):
    t = p.tokens[i]
    if t.type not in NAME_PART_TYPES and t.raw != "(":
        return lvs_supplies._boundary(p, i)
    if not head(p, i, _KEYS):
        if p.tokens[i+1].raw in {":", "::"} and p.tokens[lvs_supplies._name_end(p, i)].raw in {":", "::"}:
            return False
        if p._field_definition(i) or lvs_supplies._statement(p, i):
            return True
    elif t.value in _SIDES and (hit := match_selector_command(p.tokens, i)):
        # A side can precede another command or a definition named like its suffix.
        if p.tokens[hit[1]].raw not in {":", "::"} and not p._field_definition(hit[1]-1):
            return True

    op = atom_end(p, i)
    if op is None or p.tokens[op].type != T.IDENT or op < lvs_supplies._name_end(p, i):
        return False
    if p.tokens[op+1].raw in {":", "::"} or p._field_definition(op):
        return False
    # A postfix bound belongs to the preceding layer, not the pattern list.
    kind, _, end = p._segmenter.expression_head(op)
    j = p._next_non_newline_index(end if kind else op+1)
    word = p.tokens[op].value
    if kind in {"selection", "width"}:
        return p.tokens[j].raw in p._segmenter.config.comparison_symbols
    if word == "SIZE":
        return head(p, j, {"BY"})
    if word == "COPY":
        return not p._segmenter.can_start_expression_token(p.tokens[j]) or p._field_definition(j)
    if word == "AND" and p.tokens[j].raw in p._segmenter.config.comparison_symbols:
        return True
    if t.raw == "(":
        return word in p._segmenter.config.infix_words or word == "NOT"
    if not next_field_infix(p, i):
        return False
    if not kind and word == "NOT" and head(p, j, p._segmenter.config.prefix_boolean_ops):
        op = j
    return not _prefix_operation(p, op)


def _error(p, message, i):
    end = i
    while not _boundary(p, end):
        t = p.tokens[end]
        if t.raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif t.raw == "(":
            end = atom_end(p, end) or end+1
        elif t.type in NAME_PART_TYPES or t.raw == "?":
            end = lvs_supplies._name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _pattern(p, i):
    t, following = p.tokens[i:i+2]
    if t.raw == "$" and t.end_offset == following.offset and "$" + following.raw.upper() in lvs_supplies._SYSTEM:
        end = i+2
    elif t.type in {T.IDENT, T.STRING} or t.raw == "?" or (
            (t.type == T.NUMBER or t.raw == ".") and t.end_offset == following.offset
            and (following.type in {T.IDENT, T.NUMBER} or following.raw == "?")):
        end = lvs_supplies._name_end(p, i)
    else:
        return None
    if p.tokens[end].raw in {":", "::"}:
        _error(p, "Incomplete qualified net name", end)
    for j in range(i, end):
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _error(p, "Unterminated net name", j)
    p.pos = end
    if t.type == T.STRING and end == i+1:
        return p._finish_node(ast.StringLiteral(t.value), i)
    name = "".join(part.raw for part in p.tokens[i:end])
    return p._finish_node(ast.TraceName(name), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    opening = p._next_non_newline_index()
    if not head(p, opening, {"FILTER"}) or _boundary(p, opening):
        _error(p, "LVS PREFER NETS requires FILTER", opening)
    p.pos = opening + 1
    names = []
    i = p._next_non_newline_index()
    while not head(p, i, _KEYS) and not _boundary(p, i):
        pattern = _pattern(p, i)
        if pattern is None:
            break
        names.append(pattern)
        i = p._next_non_newline_index()
    if not names:
        _error(p, "Expected a preferred net name after FILTER", i)
    args = [p._finish_node(ast.GeometryOption("FILTER", names), opening)]
    for side in _SIDES:
        if head(p, i, {side}) and not _boundary(p, i):
            p.pos = i+1
            args.append(p._finish_node(ast.GeometryOption(side, []), i))
            i = p._next_non_newline_index()
    if not _boundary(p, i):
        t = p.tokens[i]
        if head(p, i, _KEYS) or t.raw == "[" or t.raw in p._segmenter.config.comparison_symbols:
            _error(p, "Unexpected option in LVS PREFER NETS", i)
        if len(args) > 1 and (t.type in {T.IDENT, T.STRING} or t.raw == "?"):
            _error(p, "Preferred net names must precede LAYOUT and SOURCE", i)
        _error(p, "Unexpected extra value after LVS PREFER NETS", i)
    return ast.Directive(words, args, **p._loc(start))


def validate(v, node, scope):
    for name in node.arguments[0].arguments:
        text = lvs_supplies._text(name)
        if not text:
            v.error("semantic.directive.invalid_value", "Expected a nonempty net name", name)
        elif ascii_name_key(text) in lvs_supplies._SYSTEM:
            v.error(_VARIABLE, "Expected a string variable for the net name", name)


def finish(v, statements):
    # Only earlier declarations can substitute a pattern. Unbound names are literals.
    invalid = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain:
            continue
        if isinstance(node, ast.VariableDef):
            if node.environment or any(isinstance(x, ast.Include) for x in node.values):
                continue
            paths = set()
            for value in node.values:
                if (isinstance(value, (ast.NumberLiteral, ast.UnaryOp, ast.BinaryOp, ast.FuncCall))
                        or isinstance(value, ast.StringLiteral) and not value.value
                        or isinstance(value, ast.LayerRef) and ascii_name_key(value.name) in lvs_supplies._SYSTEM):
                    paths.add(region)
                    break
                # A bare reference inherits only overlapping earlier declarations.
                if isinstance(value, ast.LayerRef):
                    for owner in invalid.get(ascii_name_key(value.name), ()):
                        if (use := intersection(region, owner)) is not None:
                            paths.add(use)
            if paths:
                invalid.setdefault(ascii_name_key(node.name), set()).update(paths)
        elif invalid and isinstance(node, ast.Directive) and tuple(node.keywords) in HEADS:
            for name in node.arguments[0].arguments:
                key = ascii_name_key(lvs_supplies._text(name))
                if key in invalid and (level := coverage(invalid[key], region)):
                    (v.error if level == 2 else v.warning)(
                        _VARIABLE, "Expected nonempty string values for the net name", name)
