"""Fieldsolver accuracy and optional net or layer selection."""

from . import ast
from .drc_print import _statement
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES, ascii_name_key, name_from_span, spelled_name
from .pex_inductance_mode import _qualified_end
from .pex_net_selectors import _net_boundary
from .preprocessor_guards import configuration_rows, coverage
from .rule_groups import closed_string
from .tokens import TokenType as T


MODE = ("PEX", "FIELDSOLVER", "MODE")
HEADS = {MODE}
_SELECTORS = {"NETS", "EXCLUDE_NETS", "LAYERS"}
_ORIGIN = {"LAYOUTNAMES", "SOURCENAMES"}
_LEVEL = {"TOPLEVEL", "RECURSIVE"}
_RESERVED = _SELECTORS | _ORIGIN | _LEVEL | {"MEMS"}


def _boundary(p, i, selector=None, *, required=False):
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        end = _qualified_end(p, i)
        if p.tokens[end].raw in {":", "::"}:
            return False
        if _statement(p, i):
            return True
        # A complete prefix operation can follow a list item. If the preceding
        # operand cannot be a field here, keep it with the infix operation.
        keyword = head(p, i, _RESERVED)
        name = selector is not None and t.type != T.NUMBER and not keyword
        if selector == "NETS":
            name = t.type == T.STRING and end == i+1
        if required and name:
            return False
        # A keyword on a fresh line can itself be the operation's input.
        if not name and (not keyword or p.tokens[i-1].type == T.NEWLINE) and next_field_infix(p, i):
            return True
    return _net_boundary(p, i, False)


def _bad(p, i, message):
    end = i
    while not _boundary(p, end):
        token = p.tokens[end]
        if token.raw == "[":
            end = p._segmenter.closing_bracket(end) or end
        elif token.raw == "(":
            end = (atom_end(p, end) or end+1) - 1
        elif token.type in NAME_PART_TYPES:
            end = _qualified_end(p, end) - 1
        end = p._next_non_newline_index(end+1)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _option(p, args, choices):
    i = p._next_non_newline_index()
    if head(p, i, choices) and not _boundary(p, i):
        p.pos = i + 1
        key = p.tokens[i].value
        args.append(p._finish_node(ast.GeometryOption(key, []), i))
        return key


def _name(p, i, selector):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.STRING} or head(p, i, _RESERVED):
        _bad(p, i, "Expected a name after " + selector)
    end = _qualified_end(p, i)
    if p.tokens[end].raw in {":", "::"}:
        _bad(p, end, "Incomplete qualified name")
    if selector == "NETS" and (t.type != T.STRING or end != i + 1):
        _bad(p, i, "Expected a quoted net name")
    for j in range(i, end, 2):
        part = p.tokens[j]
        if part.type == T.STRING and not closed_string(part.raw):
            _bad(p, j, "Unterminated name")
        if part.type == T.IDENT and "?" in part.raw:
            _bad(p, j, "Quote wildcard names")
    p.pos = end
    if t.type == T.STRING and end == i + 1:
        field = ast.StringLiteral(t.value)
    elif selector == "LAYERS":
        field = ast.LayerRef(spelled_name(p.tokens, i, end, name_from_span(p.tokens, i, end)))
    else:
        # EXCLUDE_NETS also has a worked form with bare names.
        field = ast.TraceName("".join(token.raw for token in p.tokens[i:end]))
    return p._finish_node(field, i)


def parse(p, words, end):
    start = p._cur()
    i = p._next_non_newline_index(end)
    t = p.tokens[i]
    if t.type == T.NUMBER and t.raw in {"200", "600"} and not p._field_definition(i):
        mode = ast.NumberLiteral(t.value)
    elif head(p, i, {"MEMS"}):
        mode = ast.GeometryOption("MEMS", [])
    else:
        _bad(p, i, "Expected 200, 600 or MEMS in PEX FIELDSOLVER MODE")
    p.pos = i + 1
    args = [p._finish_node(mode, i)]
    selector = _option(p, args, _SELECTORS)
    if selector:
        if selector != "LAYERS":
            _option(p, args, _ORIGIN)
            _option(p, args, _LEVEL)
        first = len(args)
        # An infix operation on a fresh row is not the missing first name.
        i = p._next_non_newline_index()
        while not _boundary(p, i, selector, required=len(args) == first and i == p.pos):
            args.append(_name(p, i, selector))
            i = p._next_non_newline_index()
        if len(args) == first:
            _bad(p, i, "Expected a name after " + selector)
    else:
        i = p._next_non_newline_index()
        if not _boundary(p, i):
            _bad(p, i, "Unexpected field after PEX FIELDSOLVER MODE")
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    args = node.arguments
    layers = len(args) > 1 and args[1].kind == "LAYERS"
    for i, arg in enumerate(args):
        yield ("layer" if layers and i >= 2 else "literal"), arg


def validate(v, node, scope):
    for role, field in fields(node):
        if isinstance(field, ast.StringLiteral) and not field.value:
            v.error("semantic.directive.invalid_value", "Expected a nonempty name", field)
        elif role == "layer":
            name = field.value if isinstance(field, ast.StringLiteral) else field.name
            v._warn_unknown_layer("semantic.reference.undefined", name, field, scope, named=True)


def finish(v, statements):
    singletons = {None: set(), "EXCLUDE_NETS": set()}
    nets = {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) != MODE:
            continue
        args = node.arguments
        selector = args[1].kind if len(args) > 1 else None
        if selector in singletons:
            owners = singletons[selector]
            if level := coverage(owners, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.pex.duplicate_solver_mode", "Repeated fieldsolver mode setting", node)
            owners.add(region)
        elif selector == "NETS":
            # Only compare identical selectors in the same naming and search scope.
            mode = args[0].value if isinstance(args[0], ast.NumberLiteral) else "MEMS"
            source = recursive = False
            for field in args[2:]:
                if isinstance(field, ast.GeometryOption):
                    source |= field.kind == "SOURCENAMES"
                    recursive |= field.kind == "RECURSIVE"
                elif field.value:
                    seen = nets.setdefault((source, recursive, ascii_name_key(field.value)), {})
                    if any(m != mode and coverage(paths, region) for m, paths in seen.items()):
                        v.warning("semantic.pex.solver_mode_conflict", "Different modes for the same net", field)
                    seen.setdefault(mode, set()).add(region)
