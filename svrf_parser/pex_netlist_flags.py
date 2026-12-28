"""Connection output and case controls for PEX netlists."""

from . import ast, directive_scalars, layer_fields, pex_netlist, pex_netlist_comments
from .exceptions import ParseError
from .measurement_fields import atom_end, head, next_field_infix
from .name_syntax import NAME_PART_TYPES
from .pex_net_selectors import _name_end
from .pex_netlist_files import _prefix_operation
from .preprocessor_guards import configuration_rows, coverage_excluding
from .tokens import TokenType as T


CONNECTION = (*pex_netlist.NETLIST, "CONNECTION", "SECTION")
UPPERCASE = (*pex_netlist.NETLIST, "UPPERCASE")
HEADS = {CONNECTION, UPPERCASE}
_GROUPS = ("KEYWORDS", "MODELNAMES", "PARAMETERS")
_INVALID = "semantic.directive.invalid_value"
_SHAPE = "semantic.directive.argument_shape"
_SWITCH = "Expected YES or NO"


def _boundary(p, i):
    # A complete prefix operation owns both inputs, even after a switch.
    if head(p, i, {"YES", "NO", "INST_LOC"}) and next_field_infix(p, i):
        return not _prefix_operation(p, i+1)
    if layer_fields.boundary(p, i):
        return True
    if p.tokens[i].type in NAME_PART_TYPES or p.tokens[i].raw == "(":
        op = atom_end(p, i)
        if op is not None and head(p, op, {"NET", "WITH"}):
            return p._segmenter.expression_head(op)[0] not in {None, "primary"}
        if p._segmenter.starts_infix_line(i):
            return directive_scalars.boundary(p, i, field=True)
    return False


def _issue(p, i, message):
    # A bad switch can precede a postfix selection that layer recovery misses.
    t = p.tokens[i]
    if t.type in NAME_PART_TYPES:
        end = p._next_non_newline_index(_name_end(p, i))
        if _boundary(p, end):
            raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)
    layer_fields.issue(p, i, message)


def _switch(p, i):
    # Keep misspelled switches as literal options for a diagnostic on the value.
    t = p.tokens[i]
    if (t.type != T.IDENT or p.tokens[i+1].raw in {":", "::"} or "?" in t.raw
            or t.value in _GROUPS or t.value == "INST_LOC"):
        _issue(p, i, _SWITCH)
    p.pos = i + 1
    return p._finish_node(ast.GeometryOption(t.value, []), i)


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    p.pos = end
    args = []
    i = p._next_non_newline_index()
    if tuple(words) == CONNECTION:
        if not _boundary(p, i):
            args.append(_switch(p, i))
            i = p._next_non_newline_index()
            if head(p, i, {"INST_LOC"}) and not _boundary(p, i):
                p.pos = i + 1
                args.append(p._finish_node(ast.GeometryOption("INST_LOC", []), i))
                i = p._next_non_newline_index()
    else:
        while head(p, i, _GROUPS) and not _boundary(p, i):
            j = p._next_non_newline_index(i+1)
            if _boundary(p, j):
                t = p.tokens[j]
                raise ParseError(_SWITCH, t.line, t.col, t, recovery_end=j, recovery_limit=j)
            value = _switch(p, j)
            args.append(p._finish_node(ast.GeometryOption(p.tokens[i].value, [value]), i))
            i = p._next_non_newline_index()
    if not _boundary(p, i):
        _issue(p, i, "Unexpected field after " + " ".join(words))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for option in node.arguments:
        yield "literal", option


def validate(v, node, scope):
    args = node.arguments
    if tuple(node.keywords) == CONNECTION:
        if not args:
            v.error(_SHAPE, _SWITCH, node)
        elif args[0].kind not in {"YES", "NO"}:
            v.error(_INVALID, _SWITCH, args[0])
        elif args[0].kind == "NO" and len(args) > 1:
            v.error(_INVALID, "INST_LOC requires YES", args[1])
        return
    if not args:
        v.error(_SHAPE, "Expected at least one UPPERCASE option", node)
        return
    seen = set()
    last = -1
    for group in args:
        rank = _GROUPS.index(group.kind)
        if rank in seen:
            v.error(_INVALID, "Repeated UPPERCASE option", group)
        elif rank < last:
            v.error(_INVALID, "Out-of-order UPPERCASE option", group)
        seen.add(rank)
        last = max(last, rank)
        value, = group.arguments
        if value.kind not in {"YES", "NO"}:
            v.error(_INVALID, _SWITCH, value)


def finish(v, statements):
    outputs, connection, locations, uppercase = set(), set(), set(), set()
    requests = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or not node.arguments:
            continue
        words, args = tuple(node.keywords), node.arguments
        if words in HEADS:
            requests.append((node, region))
        elif words in {pex_netlist.NETLIST, pex_netlist_comments.SIMPLE} and isinstance(args[0], ast.AstNode):
            # A model, when present, precedes the filename.
            fmt = args[2 if isinstance(args[0], ast.GeometryOption) else 1].kind
            outputs.add(region)
            if fmt in {"DSPF", "SPEF"}:
                connection.add(region)
            if fmt == "DSPF":
                locations.add(region)
            if fmt in {"DSPF", "HSPICE", "SPECTRE"}:
                uppercase.add(region)

    for node, region in requests:
        site = node
        if tuple(node.keywords) == UPPERCASE:
            supported, message = uppercase, "UPPERCASE requires DSPF, HSPICE or SPECTRE output"
        elif len(node.arguments) == 1:
            supported, message = connection, "CONNECTION SECTION requires DSPF or SPEF output"
        elif node.arguments[0].kind == "YES":
            site = node.arguments[1]
            supported, message = locations, "INST_LOC requires DSPF output"
        else:
            continue
        if level := coverage_excluding(outputs, supported, region):
            (v.error if level == 2 else v.warning)("semantic.pex.netlist_flag_format", message, site)
