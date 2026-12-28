"""LVS hcell exclusions and netlist flattening controls."""

from . import ast, lvs_spice_cells
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


EXCLUDE = ("LVS", "EXCLUDE", "HCELL")
FLATTEN = ("LVS", "FLATTEN", "INSIDE", "CELL")
HEADS = {EXCLUDE, FLATTEN}
_OPTIONS = {"NO", "YES", "LAYOUT", "SOURCE"}


def _postfix(p, op):
    if op is None or not head(p, op, {"HOLES", "DONUT", "WITH"}) or lvs_spice_cells._qualified(p, op):
        return False
    arg = p._next_non_newline_index(op+1)
    if p.tokens[op].value == "WITH":
        return (head(p, arg, {"LENGTH"})
                and p.tokens[p._next_non_newline_index(arg+1)].raw in p._segmenter.config.comparison_symbols)
    # HOLES and DONUT need no comparison, but a prefix form supplies its own input.
    return (p.tokens[op].value == "HOLES" and head(p, arg, {"INNER", "EMPTY", "SINGULAR"})
            or not p._segmenter.can_start_expression_token(p.tokens[arg]) or p._field_definition(arg)
            or arg > op+1 and p._field_starts_statement(arg))


def _name_end(p, i):
    end = i + 1
    while p.tokens[sep := p._next_non_newline_index(end)].raw in {":", "::"}:
        part = p._next_non_newline_index(sep+1)
        # A trailing separator must not bind a following statement to the name.
        if p.tokens[part].type not in NAME_PART_TYPES:
            return sep + 1
        if (p.tokens[sep].end_offset != p.tokens[part].offset
                and (p.tokens[end-1].end_offset == p.tokens[sep].offset or part != sep+1)):
            op = atom_end(p, part)
            if (p._field_definition(part) or next_field_infix(p, part) or _postfix(p, op)
                    or lvs_spice_cells._postfix(p, op, can_be_name=False)
                    or not lvs_spice_cells._qualified(p, part) and p._field_starts_statement(part)):
                return sep + 1
        end = part + 1
    return end


def _boundary(p, i, *, selecting=False, full=False):
    if p.tokens[i].type in NAME_PART_TYPES:
        end = _name_end(p, i)
        if p.tokens[end-1].raw in {":", "::"}:
            return False
        if _postfix(p, end):
            return True
    elif p.tokens[i].raw == "(" and _postfix(p, atom_end(p, i)):
        return True
    # Only in a selector slot can LAYOUT precede a longer command like TEXT DEPTH.
    if selecting and lvs_spice_cells._side(p, i, selecting=True) and not lvs_spice_cells._side(p, i):
        return False
    return lvs_spice_cells._boundary(p, i, measures=True, full=full)


def _issue(p, i, message):
    end = i
    while not _boundary(p, end, full=True):
        t = p.tokens[end]
        if t.raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif t.raw == "(":
            end = atom_end(p, end) or end + 1
        elif t.type in NAME_PART_TYPES:
            end = _name_end(p, end)
        else:
            end += 1
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _option(p, args, key):
    i = p._next_non_newline_index()
    if not head(p, i, {key}) or lvs_spice_cells._qualified(p, i) or _boundary(p, i, selecting=True):
        return False
    p.pos = i + 1
    args.append(p._finish_node(ast.GeometryOption(key, []), i))
    return True


def _sides(p, args):
    for key in ("LAYOUT", "SOURCE"):
        _option(p, args, key)


def _cell(p, i):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING}:
        _issue(p, i, "Expected a cell name")
    end = _name_end(p, i)
    if p.tokens[end-1].raw in {":", "::"}:
        _issue(p, end-1, "Incomplete qualified cell name")
    for j in range(i, end):
        if p.tokens[j].type == T.IDENT and p.tokens[j].raw.endswith("?"):
            _issue(p, j, "Quote cell names containing ?")
        if p.tokens[j].type == T.STRING and not closed_string(p.tokens[j].raw):
            _issue(p, j, "Unterminated cell name")
    return lvs_spice_cells._name(p, i, end)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    flatten = tuple(words) == FLATTEN
    mode = False
    if flatten:
        mode = _option(p, args, "NO")
        if not mode:
            _sides(p, args)
            mode = _option(p, args, "YES")
            # YES also admits a trailing side selection, unlike a cell list.
            if mode and len(args) == 1:
                _sides(p, args)
    first = len(args)
    while not _boundary(p, i := p._next_non_newline_index(), full=mode):
        if mode or flatten and head(p, i, _OPTIONS) and not lvs_spice_cells._qualified(p, i):
            _issue(p, i, "Unexpected field in LVS FLATTEN INSIDE CELL")
        args.append(_cell(p, i))
    if not mode and len(args) == first:
        _issue(p, i, "Expected a flattening mode or cell name" if flatten else "Expected a cell name")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        yield "literal", arg


def validate(v, node, scope):
    for arg in node.arguments:
        if isinstance(arg, ast.StringLiteral) and not arg.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty cell name", arg)


def finish(v, statements):
    disabled, enabled = set(), set()
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != FLATTEN:
            continue
        first = node.arguments[0]
        off = isinstance(first, ast.GeometryOption) and first.kind == "NO"
        level = coverage(enabled if off else disabled, region)
        if level:
            (v.error if level == 2 else v.warning)(
                "semantic.lvs_hcells.mixed_flatten", "NO conflicts with enabled LVS FLATTEN INSIDE CELL", node)
        (disabled if off else enabled).add(region)
