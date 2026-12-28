"""LVS extraction-warning scopes and per-type reporting limits."""

from . import ast, directive_scalars
from .exceptions import ParseError
from .layout_cell_lists import cell_field, local_owner, name_value, valid_name
from .measurement_fields import argument, head, no_extra_field, phrase, scalar_end
from .numeric_expression import constant_number, integral_operand
from .scalar_values import scoped_lookup
from .tokens import TokenType as T

HEAD = ("LVS", "REPORT", "WARNINGS")
TYPES = {"AMBIGUOUS NAMES", "GLOBAL NAMES", "OPENS", "PORTS ALSO", "PROPERTY ACCESS",
         "SHORTS", "STAMPING CONFLICTS", "UNATTACHED LABELS"}
LABEL_TYPES = {"GLOBAL NAMES", "OPENS", "SHORTS"}
SCOPES = ("HCELL ONLY", "TOP ONLY")
_PHRASES = {s.split()[0]: s for s in (*TYPES, *SCOPES, "CELL LIST", "YES", "NO")}
_KEYS = set(_PHRASES) | {"ALL"}
_BAD = "semantic.directive.invalid_value"


def _count_boundary(p, i):
    return (p.tokens[i].type == T.IDENT and p.tokens[i+1].raw not in {":", "::"}
            and p._field_starts_statement(i))


def _count(p):
    i = p._next_non_newline_index()
    if head(p, i, {"ALL"}):
        p.pos = i + 1
        return p._finish_node(ast.GeometryOption("ALL", []), i)
    t = p.tokens[i]
    if (t.type not in {T.IDENT, T.NUMBER} and t.raw not in {"(", "$", "+", "-", "!", "~"}
            or head(p, i, _KEYS) or _count_boundary(p, i) or p._field_definition(i)
            or i != p.pos and p._segmenter.starts_infix_line(i)):
        return None
    # Keep a missing operand or broken group from claiming the next statement.
    end = scalar_end(p, i, _count_boundary)
    while end is not None and p.tokens[end].type == T.NEWLINE:
        op = p._next_non_newline_index(end)
        if p.tokens[op].raw not in {"+", "-", "*", "/", "^", "%"}:
            break
        end = scalar_end(p, p._next_non_newline_index(op+1), _count_boundary)
    if end is None:
        j = p._next_non_newline_index(i+1) if t.raw in {"+", "-"} else i
        directive_scalars.issue(p, j if p.tokens[j].raw == "(" else i, "Expected a numeric warning count")
    try:
        return argument(p, _KEYS, "LVS REPORT WARNINGS", None, optional=True, numeric=True)
    except ParseError as error:
        error.recovery_end = error.recovery_limit = end
        raise


def parse(p, words, end):
    node = ast.Directive(keywords=words, arguments=[], **p._loc(p._cur()))
    p.pos = end
    while True:
        i = p._next_non_newline_index()
        label = _PHRASES.get(p.tokens[i].value) if head(p, i, _PHRASES) else None
        if label:
            tail = label.split()[1:]
            if tail and i != p.pos and p.tokens[p._next_non_newline_index(i + 1)].value != tail[0] and p._field_starts_statement(i):
                break
            p.pos = i + 1
            phrase(p, tail, label)
            if label not in TYPES:
                args = []
                if label == "CELL LIST":
                    site = cell_field(p, p._next_non_newline_index(), _KEYS, list_name=True)
                    if site is None:
                        p._field_error("Expected a layout cell list name", p.pos - 1)
                    args.append(site)
                node.arguments.append(p._finish_node(ast.GeometryOption(label, args), i))
                continue
        maximum = _count(p)
        if maximum is None:
            if label:
                directive_scalars.issue(p, i, "Expected a warning count or ALL")
            break
        labels = _count(p)
        node.arguments.append(p._finish_node(ast.ReportWarningLimit(label, maximum, labels), i))
    no_extra_field(p, "LVS REPORT WARNINGS")
    return node


def toggle(args):
    if (len(args) == 2 and all(isinstance(f, ast.GeometryOption) for f in args)
            and args[0].kind in SCOPES and args[1].kind in {"YES", "NO"}):
        return args[0].kind
    return None


def validate(v, node, scope):
    args = node.arguments
    if toggle(args):
        return
    seen = set()
    limits = 0
    selector = None
    lookup = scoped_lookup(v.scalar_values, scope, v.symbol_table.guards)
    for i, f in enumerate(args):
        if isinstance(f, ast.ReportWarningLimit):
            limits += 1
            key = f.warning_type
            if key in seen or seen and (key is None or None in seen):
                v.error(_BAD, "Warning types must be distinct; an untyped limit must stand alone", f)
            seen.add(key)
            for j, value in enumerate((f.maximum, f.max_labels)):
                if value is None:
                    continue
                if j and key is not None and key not in LABEL_TYPES:
                    v.error(_BAD, "This warning type has no label count", value)
                elif not isinstance(value, ast.GeometryOption):
                    v._validate_value(value, scope, context="scalar")
                    x = constant_number(value, lookup=lookup, on_error=v.error, require_finite=True)
                    if x is not None and (not x.is_integer() or x < j or not integral_operand(value, lookup)):
                        v.error(_BAD, "Expected a nonnegative warning count or positive label count", value)
        elif f.kind in SCOPES or f.kind == "CELL LIST":
            if selector is not None or i and (f.kind != "CELL LIST" or i != len(args)-1):
                v.error(_BAD, "Use one cell scope; CELL LIST must precede or follow all limits", f)
            selector = f.kind
            if f.kind == "CELL LIST":
                site = f.arguments[0]
                name, namespace = name_value(site), local_owner(site, scope)
                if namespace is None and not valid_name(name):
                    v.error("semantic.cell_list.list_name", "Invalid layout cell list name", site)
                elif not (scope.macro_owner and name.upper() in scope.macro_owner.params):
                    v.cell_lists.use(site, name, scope.branch_path, "semantic.cell_list.", namespace=namespace)
        else:
            v.error(_BAD, "YES or NO requires one HCELL ONLY or TOP ONLY scope and no counts", f)
    if not limits and not any(isinstance(f, ast.GeometryOption) and f.kind in {"YES", "NO"} for f in args):
        v.error("semantic.directive.missing_argument", "Expected a warning count or a scoped toggle", node)
