"""Global and cell-list-scoped LVS gate recognition."""

from . import ast
from .command_dictionary import match_tokens
from .exceptions import ParseError
from .measurement_fields import next_field_infix, reject_bracket_field
from .name_syntax import ascii_name_key
from .preprocessor_guards import configuration_rows, coverage
from .tokens import TokenType as T


HEADS = {("LVS", "RECOGNIZE", "GATES")}
_MODES = {"ALL", "SIMPLE", "NONE"}
_FLAGS = ("MIX SUBTYPES", "XALSO", "WITHIN TOLERANCE", "WITH SUBSTRATE", "CELL LIST")
_PAIRS = dict(flag.split() for flag in _FLAGS if " " in flag)
_INVALID = "semantic.directive.invalid_value"
_PREFIX = "semantic.lvs_gate_recognition."


def _boundary(p, i, *, mode=False):
    t = p.tokens[i]
    if (t.type in {T.EOF, T.PREPROCESSOR, T.RULE_COMMENT} or t.raw in {"{", "}"}
            or p._field_definition(i)
            or t.raw == "(" and p._segmenter.starts_infix_line(i)):
        return True
    # A required mode may directly precede a prefix operation such as AND.
    if mode and _word(p, i) in _MODES:
        return False
    if next_field_infix(p, i):
        return True
    if t.type != T.IDENT or p._compact_field_end(i) != i + 1:
        return False
    # WITH can also introduce an independent geometry operation.
    return match_tokens(p.tokens, i) is not None if t.value == "WITH" else p._field_starts_statement(i)


def _word(p, i):
    t = p.tokens[i]
    if t.type == T.IDENT and p._compact_field_end(i) == i + 1:
        return t.value
    return None


def _name(p, i):
    t = p.tokens[i]
    if t.type == T.STRING:
        p.pos = i + 1
        return p._finish_node(ast.StringLiteral(t.value), i)
    if t.type not in {T.IDENT, T.NUMBER} and t.raw not in {"$", ":", "::", "?", "*"}:
        if t.raw == "[":
            p.pos = i
            reject_bracket_field(p, "Gate recognition")
        end = i
        while not _boundary(p, end):
            end = p._next_non_newline_index(end + 1)
        raise ParseError("Unexpected gate recognition field", t.line, t.col, t,
                         recovery_end=end, recovery_limit=end)
    p.pos = p._compact_field_end(i)
    return p._finish_node(ast.TraceName("".join(part.raw for part in p.tokens[i:p.pos])), i)


def parse(p, words, end):
    start = p._cur()
    p.pos = end
    args = []
    while not _boundary(p, i := p._next_non_newline_index(), mode=not args):
        key = _word(p, i)
        after = i + 1
        if key in _PAIRS:
            j = p._next_non_newline_index(after)
            tail = _PAIRS[key]
            if _word(p, j) == tail and not p._field_definition(j):
                key += " " + tail
                after = j + 1
        if key in _MODES or key in _FLAGS:
            p.pos = after
            values = []
            if key == "CELL LIST" and not _boundary(p, j := p._next_non_newline_index()):
                values.append(_name(p, j))
            args.append(p._finish_node(ast.GeometryOption(key, values), i))
        else:
            args.append(_name(p, i))
    return ast.Directive(words, args, **p._loc(start))


def _problem(args):
    if not args:
        return "semantic.directive.missing_argument", "Expected a gate recognition mode", None
    if not isinstance(args[0], ast.GeometryOption) or args[0].kind not in _MODES:
        return _INVALID, "Expected ALL, SIMPLE or NONE", args[0]
    last = -1
    for field in args[1:]:
        if (not isinstance(field, ast.GeometryOption) or field.kind not in _FLAGS
                or _FLAGS.index(field.kind) <= last):
            return _INVALID, "Invalid gate recognition option or option order", field
        last = _FLAGS.index(field.kind)
        if field.kind == "CELL LIST":
            if not field.arguments:
                return "semantic.directive.argument_shape", "Expected a name after CELL LIST", field
            site, = field.arguments
            if isinstance(site, ast.StringLiteral) and not site.value:
                return _INVALID, "Expected a nonempty cell list name", site
    return None


def validate(v, node, scope):
    if problem := _problem(node.arguments):
        code, message, site = problem
        v.error(code, message, site or node)


def finish(v, statements):
    defaults, lists = set(), {}
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not certain or not isinstance(node, ast.Directive) or tuple(node.keywords) not in HEADS:
            continue
        args = node.arguments
        if _problem(args):
            continue
        if args[-1].kind == "CELL LIST":
            site, = args[-1].arguments
            name = site.value if isinstance(site, ast.StringLiteral) else site.name
            settings = lists.setdefault(ascii_name_key(name), {})
            # Flags have no effect when recognition is disabled.
            signature = tuple(f.kind for f in (args[:1] if args[0].kind == "NONE" else args[:-1]))
            level = coverage((r for key, paths in settings.items() if key != signature for r in paths), region)
            settings.setdefault(signature, set()).add(region)
            code, message = "conflict", "Conflicting gate recognition settings for the same cell list"
        else:
            level = coverage(defaults, region)
            defaults.add(region)
            site, code, message = node, "duplicate", "Repeated global gate recognition setting"
        if level:
            report = v.error if level == 2 else v.warning
            report(_PREFIX + code, message, site)
