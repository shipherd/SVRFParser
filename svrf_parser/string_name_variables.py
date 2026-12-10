"""Check string-variable substitution in literal top-cell and net name fields."""

from . import ast
from .layout_inputs import PRIMARIES, SOURCE_PRIMARY
from .name_syntax import ascii_name_key
from .preprocessor_guards import coverage, coverage_excluding
from . import virtual_connect

_OTHER, _EMPTY, _WHITESPACE, _NON_STRING = range(4)
_STRING = {_NON_STRING}
_NET = {_NON_STRING, _EMPTY}
_LAYOUT = {_NON_STRING, _EMPTY, _WHITESPACE}
_WS = frozenset(" \t\r\n\v\f")
_CODE = "semantic.input.top_cell_variable"


def _shape(node, scope, region):
    if not node.environment and not any(isinstance(x, ast.Include) for x in node.values):
        if len(node.values) != 1:
            return _NON_STRING
        x = node.values[0]
        if isinstance(x, ast.StringLiteral):
            if not x.value:
                return _EMPTY
            if not _WS.isdisjoint(x.value):
                return _WHITESPACE
        elif isinstance(x, (ast.NumberLiteral, ast.UnaryOp, ast.BinaryOp, ast.FuncCall)):
            return _NON_STRING
        elif isinstance(x, ast.LayerRef) and scope.level(x.name.upper(), region, _STRING) == 2:
            return _NON_STRING
    # An environment value or unresolved substitution is not provably invalid.
    return _OTHER


class _Scope:
    def __init__(self, parent=None):
        self.parent = parent
        self.names = {}

    def bind(self, name, kind, region):
        self.names.setdefault(name, {}).setdefault(kind, set()).add(region)

    def level(self, name, query, invalid):
        hidden = set()
        bad = safe = False
        scope = self
        while scope is not None:
            rows = scope.names.get(name, {})
            for kind, owners in rows.items():
                if coverage_excluding(owners, hidden, query):
                    if kind in invalid:
                        bad = True
                    else:
                        safe = True
            if rows:
                # A local declaration masks outer ones only where it is active.
                hidden.update(*rows.values())
                if coverage(hidden, query) == 2:
                    return 2 if bad and not safe else int(bad)
            scope = scope.parent
        return int(bad)  # An unbound bare name is a literal, not an unresolved variable.


def validate(v, statements, watched):
    guards = v.symbol_table.guards
    watched = watched | v.expression_contexts.scalar_bound_names
    stack = [(iter(statements), guards.root, _Scope())]
    while stack:
        items, region, scope = stack[-1]
        n = next(items, None)
        if n is None:
            stack.pop()
        elif isinstance(n, ast.VariableDef):
            name = n.name.upper()
            if name in watched:
                scope.bind(name, _shape(n, scope, region), region)
        elif isinstance(n, ast.Directive):
            head = tuple(n.keywords)
            if head in (virtual_connect.NAME, virtual_connect.BOX_NAME):
                for site in virtual_connect.bare_nets(n):
                    level = scope.level(ascii_name_key(site.name), region, _NET)
                    if level:
                        (v.error if level == 2 else v.warning)(virtual_connect.PREFIX + "net_variable",
                                                              "Expected one nonempty string for the net name", site)
            elif head in PRIMARIES and n.arguments and isinstance(site := n.arguments[0], ast.TraceName):
                layout = head != SOURCE_PRIMARY
                level = scope.level(site.name.upper(), region, _LAYOUT if layout else _STRING)
                if level:
                    message = ("Expected one nonempty string without whitespace for the layout top cell" if layout
                               else "Expected one string for the source top cell")
                    (v.error if level == 2 else v.warning)(_CODE, message, site)
        elif isinstance(n, ast.IfDef):
            for yes, body in ((False, n.else_body), (True, n.then_body)):
                if body and (arm := guards.arm(region, id(n), yes)) is not None:
                    stack.append((iter(body), arm, scope))
        elif isinstance(n, ast.IfExpr):
            # Each runtime test is local to this IF. ELSEIF sees only the remainder.
            arms, remaining = [], region
            for test, body in ((n.condition, n.then_body), *n.elseifs):
                if body:
                    arms.append((iter(body), guards.arm(remaining, id(test), True), scope))
                remaining = guards.arm(remaining, id(test), False)
            if n.else_body:
                arms.append((iter(n.else_body), remaining, scope))
            stack.extend(reversed(arms))
        elif isinstance(n, (ast.DMacro, ast.RuleCheckBlock, ast.PropertyBlock)):
            local = _Scope(scope)
            params = n.params if isinstance(n, ast.DMacro) else n.properties if isinstance(n, ast.PropertyBlock) else ()
            for name in params:
                if name.upper() in watched:
                    local.bind(name.upper(), _OTHER, region)
            stack.append((iter(n.body), region, local))
        elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)):
            if n.parse_status in {"plaintext", "literal"}:
                stack.append((iter(n.body), region, scope))
        elif isinstance(n, (ast.DfmSpec, ast.PercLoad)):
            stack.append((iter(n.body), region, scope))
