"""PERC LDL probe distribution, PEX pad lists and probe-to-pad mappings."""

from . import ast, layer_fields
from .layout_cell_lists import name_value
from .measurement_fields import next_field_infix
from .name_syntax import NAME_PART_TYPES
from .perc_ldl_reduce import _issue, _operand
from .pex_net_selectors import _name_end
from .rule_groups import closed_string
from .tokens import TokenType as T


DISTRIBUTE = ("PERC", "LDL", "DISTRIBUTE", "PROBE")
PEX_PAD = ("PERC", "LDL", "PEX", "PAD", "LAYER")
PROBE_PAD = ("PERC", "LDL", "PROBE", "PAD", "LAYERS")
HEADS = {DISTRIBUTE, PEX_PAD, PROBE_PAD}
_INVALID = "semantic.directive.invalid_value"


def parse(p, words, end) -> ast.Directive:
    start = p._cur()
    command = tuple(words)
    if p._field_definition(end-1):
        _issue(p, end-1, "Incomplete PERC LDL statement")
    p.pos = end
    args = []
    while True:
        i = p._next_non_newline_index()
        t = p.tokens[i]
        # A qualifier can start a new line, but cannot borrow the next statement's name.
        end = _name_end(p, i, wrap=True) if t.type in NAME_PART_TYPES else i
        if end != i and p.tokens[end].raw in {":", "::"}:
            _issue(p, end, "Expected a qualified layer name", after=end+1)
        full = command == DISTRIBUTE and len(args) == 1 or command == PROBE_PAD and len(args) == 2
        if full and next_field_infix(p, i):
            break
        # A wrapped keyword is part of the name, not a new command.
        if end > i+1 and p.tokens[i+1].type == T.NEWLINE:
            if p._field_definition(i) or (next_field_infix(p, i) and layer_fields.boundary(p, end-1)):
                break
        elif layer_fields.boundary(p, i):
            break
        if full or t.type not in {T.IDENT, T.STRING}:
            _issue(p, i, "Unexpected field in " + " ".join(words), after=end)
        if command == DISTRIBUTE and t.type == T.IDENT and t.value == "ALL" and end == i+1:
            p.pos = end
            args.append(p._finish_node(ast.GeometryOption("ALL", []), i))
            continue
        for j in range(i, end):
            part = p.tokens[j]
            if part.type == T.STRING:
                if not closed_string(part.raw):
                    _issue(p, j, "Unterminated quoted layer name", after=end)
                if end > i+1 and not part.value:
                    _issue(p, j, "Empty layer name component", after=end)
            # A trailing question mark can be part of an identifier token.
            if part.type == T.IDENT and part.raw.endswith("?"):
                _issue(p, j, "Layer patterns must be quoted", after=end)
        args.append(_operand(p, i, end, cells=False))
    return ast.Directive(words, args, **p._loc(start))


def fields(node):
    for arg in node.arguments:
        if isinstance(arg, ast.GeometryOption):
            yield "literal", arg
        else:
            name = name_value(arg)
            yield ("literal" if "*" in name or "?" in name else "layer"), arg


def validate(v, node, scope):
    command = tuple(node.keywords)
    if len(node.arguments) < (2 if command == PROBE_PAD else 1):
        v.error("semantic.directive.missing_argument", "Missing layer selector in " + " ".join(command), node)
    for role, arg in fields(node):
        if isinstance(arg, ast.GeometryOption):
            continue
        name = name_value(arg)
        if not name:
            v.error(_INVALID, "Expected a nonempty layer name", arg)
        elif role == "literal":
            if command != PEX_PAD or not isinstance(arg, ast.StringLiteral):
                v.error(_INVALID, "Only PEX pad lists accept fully quoted layer patterns", arg)
        elif command != PROBE_PAD:
            # The probe/pad pair can be supplied by external 3DPERC layer lists.
            v._warn_unknown_layer("semantic.reference.undefined", name, arg, scope, named=True)
