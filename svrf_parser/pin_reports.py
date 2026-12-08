"""Device selectors for pin-swap reporting and their comparison database."""

from . import ast
from .conditional_fields import OPENERS, field_choice
from .measurement_fields import atom_end, head, no_extra_field
from .preprocessor_guards import coverage, guarded_fields
from .results_database import destination
from .tokens import TokenType as T

PINS = ("LVS", "REPORT", "PINSWAPPED")
SVDB = ("MASK", "SVDB", "DIRECTORY")
HEADS = {PINS, SVDB}
FLAGS = ("QUERY", "CCI", "PINLOC", "NOPINLOC", "XRC", "XACT", "NOPEXPCELLS", "RECON", "SI",
         "ANNOTATE DEVICES", "IXF", "NXF", "PHDB", "GDSII", "XDB", "DV", "SLPH", "NETLIST",
         "NOFLAT", "BY GATE", "OMN", "MUWDB", "XFORMS")
_TAILS = {parts[0]: parts[1:] for parts in (s.split() for s in FLAGS)}
_CONFLICT = {"PINLOC": "NOPINLOC", "NOPINLOC": "PINLOC", "XRC": "XACT", "XACT": "XRC"}
MODES = {"CCI", "QUERY", "XDB"}


def _next_expression(p, i):
    if i == p.pos:
        return False
    if p._segmenter.starts_infix_line(i):
        return True
    end = atom_end(p, i)
    if end is None:
        return False
    op = p.tokens[end]
    # An attached hyphen can be part of a device name. A separate operator
    # belongs to a new expression; it is never another literal selector.
    return (op.raw in {"?", "+", "-", "*", "/", "%", "^", "==", "!=", "<", "<=", ">", ">=", "&&", "||"}
            and (op.offset != p.tokens[end-1].end_offset or p.tokens[i].type == T.NUMBER or p.tokens[i].raw == "("))


def _name(p, i, *, model=False):
    t = p.tokens[i]
    if t.type not in {T.IDENT, T.NUMBER, T.STRING} or p._field_definition(i):
        return None
    end = i+1 if t.type == T.STRING else p._compact_field_end(i)
    if (not model and (_next_expression(p, i) or
            end == i+1 and t.type == T.IDENT and (i != p.pos or p.tokens[end].raw != "(") and p._field_starts_statement(i))):
        return None
    if model and i != p.pos and p._field_starts_statement(i) and p.tokens[p._next_non_newline_index(end)].raw != ")":
        return None
    p.pos = end
    name = ast.StringLiteral(t.value) if t.type == T.STRING else ast.TraceName("".join(k.raw for k in p.tokens[i:end]))
    return p._finish_node(name, i)


def _by_gate(p, i):
    return head(p, i, {"BY"}) and head(p, p._next_non_newline_index(i+1), {"GATE"})


def _flag(p, i):
    if not head(p, i, _TAILS) or (_next_expression(p, i) or p._segmenter.starts_infix_line(i)) and not _by_gate(p, i+1):
        return None
    key = p.tokens[i].value
    p.pos = i+1
    for tail in _TAILS[key]:
        j = p._next_non_newline_index()
        if not head(p, j, {tail}):
            p._field_error(key+" requires "+tail, j)
        p.pos = j+1
        key += " "+tail
    return p._finish_node(ast.GeometryOption(key, []), i)


def parse(p, words, end):
    if tuple(words) == SVDB:
        node = destination(p, words, end, following_option=_by_gate)
        if not node.arguments:
            return node
        while True:
            i = p._next_non_newline_index()
            t = p.tokens[i]
            flag = (field_choice(p, i, _flag) if t.type == T.PREPROCESSOR and t.value in OPENERS else _flag(p, i))
            if flag is None:
                break
            node.arguments.append(flag)
        no_extra_field(p, "MASK SVDB DIRECTORY")
        return node

    node = ast.Directive(keywords=words, **p._loc(p._cur()))
    p.pos = end
    i = p._next_non_newline_index()
    if head(p, i, {"ORIGINAL"}) and head(p, j := p._next_non_newline_index(i+1), {"SUBTYPE"}):
        p.pos = j+1
        node.arguments.append(p._finish_node(ast.GeometryOption("ORIGINAL SUBTYPE", []), i))
    while True:
        i = p._next_non_newline_index()
        elem = _name(p, i)
        if elem is None:
            if p.tokens[i].raw in {"(", ")"} and not _next_expression(p, i):
                p._field_error("Expected a PINSWAPPED element before parentheses", i)
            break
        model = None
        j = p._next_non_newline_index()
        if p.tokens[j].raw == "(" and not _next_expression(p, j):
            p.pos = j+1
            k = p._next_non_newline_index()
            model = _name(p, k, model=True)
            if model is None:
                p._field_error("Expected a PINSWAPPED model name", k)
            if not p._take_field_token(T.SYMBOL, ")"):
                p._field_error("Expected ) after PINSWAPPED model name")
        node.arguments.append(p._finish_node(ast.DeviceSelector(elem, model), i))
    return node


def validate(v, node, scope):
    args = node.arguments
    if tuple(node.keywords) == PINS:
        selectors = [a for a in args if isinstance(a, ast.DeviceSelector)]
        if not selectors:
            v.error("semantic.directive.missing_argument", "PINSWAPPED requires at least one device element", node)
        for sel in selectors:
            for field in (sel.component_type, sel.component_subtype):
                if isinstance(field, ast.StringLiteral) and not field.value:
                    v.error("semantic.directive.invalid_value", "Expected a nonempty device name", field)
        return
    if not args:
        v.error("semantic.directive.missing_argument", "Expected an SVDB directory name", node)
        return
    if not args[0].value:
        v.error("semantic.directive.invalid_value", "Expected a nonempty SVDB directory name", args[0])
    seen = {}
    guards = v.symbol_table.guards
    for flag, region in guarded_fields(args[1:], guards, guards.resolve(scope.branch_path)):
        if flag.kind in _CONFLICT:
            level = coverage(seen.get(_CONFLICT[flag.kind], ()), region)
            if level:
                (v.error if level == 2 else v.warning)("semantic.svdb.conflict", "Incompatible SVDB directory options", flag)
            seen.setdefault(flag.kind, set()).add(region)
