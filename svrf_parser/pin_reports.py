"""Device selectors for pin-swap reporting and their comparison database."""

from . import ast
from .conditional_fields import OPENERS, field_choice
from .drc_print import _postfix
from .exceptions import ParseError
from .lvs_spice_option import _prefix_operation
from .measurement_fields import atom_end, head
from .pex_netlist_files import _missing_env_name
from .preprocessor_guards import coverage, guarded_fields
from .rule_groups import closed_string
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


def _svdb_boundary(p, i, *, directory=False):
    t = p.tokens[i]
    if t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw == "}" or p._field_definition(i):
        return True
    if t.raw == "[":
        return head(p, p._next_non_newline_index(i+1), {"PROPERTY"})
    if t.type == T.IDENT and p._compact_field_end(i, path=True) == i+1 and p._field_starts_statement(i):
        return True
    if not p._segmenter.starts_infix_line(i):
        if directory and t.type == T.NUMBER and p._compact_field_end(i, path=True) > i+1:
            return False
        return _next_expression(p, i)
    # BY starts an option even if its required GATE is malformed. A prefix
    # operation with its own inputs likewise does not need the preceding field.
    op = atom_end(p, i)
    if p.tokens[op].value == "BY" or p._field_definition(op):
        return False
    if _postfix(p, op):
        return True
    if head(p, op, p._segmenter.config.infix_words):
        return not _prefix_operation(p, op)
    return not p._field_starts_statement(op)


def _svdb_error(p, i, message):
    end = i
    while not _svdb_boundary(p, end):
        if p.tokens[end].raw == "[":
            end = (p._segmenter.closing_bracket(end) or end) + 1
        elif p.tokens[end].raw == "(":
            end = atom_end(p, end) or end+1
        else:
            end = p._compact_field_end(end, path=True)
        end = p._next_non_newline_index(end)
    t = p.tokens[i]
    raise ParseError(message, t.line, t.col, t, recovery_end=end, recovery_limit=end)


def _svdb_key(p, i, choices):
    return head(p, i, choices) and p._compact_field_end(i, path=True) == i+1 and not _svdb_boundary(p, i)


def _flag(p, i):
    if not _svdb_key(p, i, _TAILS):
        return None
    key = p.tokens[i].value
    p.pos = i+1
    for tail in _TAILS[key]:
        j = p._next_non_newline_index()
        if not _svdb_key(p, j, {tail}):
            _svdb_error(p, j, key+" requires "+tail)
        p.pos = j+1
        key += " "+tail
    return p._finish_node(ast.GeometryOption(key, []), i)


def parse(p, words, end):
    if tuple(words) == SVDB:
        node = ast.Directive(keywords=words, **p._loc(p._cur()))
        p.pos = end
        i = p._next_non_newline_index()
        if _svdb_boundary(p, i, directory=True):
            return node
        if p.tokens[i].type == T.STRING and not closed_string(p.tokens[i].raw):
            _svdb_error(p, i, "Unterminated SVDB directory name")
        name = p._located_literal_field(path=True)
        if name is None:
            _svdb_error(p, i, "Expected an SVDB directory name")
        node.arguments.append(name)
        while True:
            i = p._next_non_newline_index()
            t = p.tokens[i]
            flag = (field_choice(p, i, _flag) if t.type == T.PREPROCESSOR and t.value in OPENERS else _flag(p, i))
            if flag is None:
                break
            node.arguments.append(flag)
        if not _svdb_boundary(p, i):
            _svdb_error(p, i, "Unexpected field after MASK SVDB DIRECTORY")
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
    elif _missing_env_name(args[0].value):
        v.error("semantic.directive.invalid_value", "Expected an environment variable name in SVDB directory", args[0])
    seen = {}
    guards = v.symbol_table.guards
    for flag, region in guarded_fields(args[1:], guards, guards.resolve(scope.branch_path)):
        if flag.kind in _CONFLICT:
            level = coverage(seen.get(_CONFLICT[flag.kind], ()), region)
            if level:
                (v.error if level == 2 else v.warning)("semantic.svdb.conflict", "Incompatible SVDB directory options", flag)
            seen.setdefault(flag.kind, set()).add(region)
