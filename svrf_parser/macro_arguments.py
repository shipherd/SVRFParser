"""Numeric contracts for actual macro arguments, distinct from variable expressions."""

from collections import defaultdict
from typing import NamedTuple

from . import ast
from .name_syntax import ascii_name_key
from .numeric_expression import constant_number
from .preprocessor_guards import compatible, coverage, immutable_arm, intersection
from .semantic_macros import direct_macro, distinct_params


def signed_literal(node):
    return (isinstance(node, ast.UnaryOp) and node.op in {"+", "-"}
            and isinstance(node.operand, ast.NumberLiteral)
            and not (node.operand.source_text or "").startswith("("))


def numeric_argument(arg):
    """The expression in a numeric actual, excluding bare names and strings."""
    if isinstance(arg, ast.MacroNumericArgument):
        return arg.expression
    if isinstance(arg, ast.NumberLiteral) or signed_literal(arg):
        return arg
    return None


def check_arguments(validator, node, scope):
    owner = scope.macro_owner
    args = node.cmacro_args if isinstance(node, ast.Device) else node.arguments
    params = owner.params if owner is not None else ()
    dependent = False
    asserted = ()
    if owner is None and (macro := direct_macro(validator.symbol_table, node)) is not None:
        from .dfm_assert import validate_call
        asserted = validate_call(validator, macro, node, scope)

    def reference(ref):
        nonlocal dependent
        if ascii_name_key(ref.name) not in params:
            validator.error("semantic.macro.numeric_variable", "A macro numeric expression cannot use a variable", ref)
        else:
            dependent = True
        return None  # A formal can be numeric only after substitution.

    for arg in args:
        if isinstance(arg, ast.MacroNumericArgument):
            if arg in asserted:
                continue  # The NUMBER operand was checked in the caller's scalar scope.
            constant_number(arg.expression, lookup=reference, on_error=validator.error)
        elif (isinstance(arg, ast.AstNode) and not isinstance(arg, (ast.LayerRef, ast.StringLiteral))
              and numeric_argument(arg) is None):
            validator.error("semantic.macro.argument_expression", "Enclose a macro numeric expression in parentheses", arg)
    return dependent


def _domain_term(expr):
    if isinstance(expr, ast.BinaryOp) and expr.op in {"/", "%"}:
        return expr.right
    return expr


def _origin(sites, fallback):
    site = None
    for actual in sites:
        if site is not None and actual is not site:
            return fallback
        site = actual
    return site


def _range_term(expr, lookup):
    # Finite checks report the whole operand. Narrow only on failure, with a
    # fixed probe budget even for very long left-associated expressions.
    def fails(term, resolve):
        errors = []
        constant_number(term, lookup=resolve, on_error=lambda *_: errors.append(True), require_finite=True)
        return bool(errors)

    for _ in range(16):
        if isinstance(expr, ast.BinaryOp):
            children = (expr.left, expr.right)
        elif isinstance(expr, ast.FuncCall):
            children = expr.args
        elif isinstance(expr, ast.UnaryOp):
            children = (expr.operand,)
        else:
            return expr
        for child in children:
            if fails(child, lookup):
                expr = child
                break
        else:
            return expr
    # Do not blame an actual for a deeper constant failure in the definition.
    return None if fails(expr, None) else expr


class DirectBindings:
    """Map direct operands to caller sites without substituting inside actuals."""

    def __init__(self, macro, call, caller=None):
        self.call = call
        self.arguments = dict(zip(macro.params, call.arguments, strict=True))
        self.caller = caller
        self.values = {}

    def actual(self, ref):
        if isinstance(ref, ast.LayerRef):
            return self.arguments.get(ascii_name_key(ref.name))
        return None

    def sites(self, expr):
        for ref in expr.walk():
            if (actual := self.actual(ref)) is not None:
                yield actual

    def lookup(self, ref):
        actual = self.actual(ref)
        return self.caller(ref) if actual is None else self.values[actual]

    def inputs(self, expr, read):
        """Visit each actual once per call, and identify this operand's origin."""
        site = None
        for actual in self.sites(expr):
            site = self.call if site is not None and site is not actual else actual
            if actual not in self.values:
                self.values[actual] = read(actual)
        return site

    def number(self, expr, read, report):
        # A failed fold can stop before a later numeric formal.
        site = self.inputs(expr, read)
        if site is None:
            return None, None

        def issue(code, message, term):
            if code == "semantic.numeric.domain":
                term = _domain_term(term)
            elif code == "semantic.directive.invalid_value":
                term = _range_term(term, self.lookup)
                if term is None:
                    return
            else:
                return  # Grammar errors belong to the definition.
            site = _origin(self.sites(term), self.call)
            if site is not None:
                report(code, message, site)

        x = constant_number(expr, lookup=self.lookup, on_error=issue, require_finite=True)
        return x, site


def _bind(arg, env, root, report):
    """Return (is numeric, known value, diagnostic origin), or None for an invalid expression."""
    site = root or arg
    if isinstance(arg, ast.LayerRef):
        return env.get(ascii_name_key(arg.name), (False, None, site, arg.source_text or arg.name))
    if not isinstance(arg, ast.MacroNumericArgument):
        if numeric_argument(arg) is not None:
            return True, constant_number(arg), site, arg.source_text
        return False, None, site, arg.source_text
    origins, bad = set(), False

    def lookup(ref):
        nonlocal bad
        val = env.get(ascii_name_key(ref.name))
        if val is None:
            return None
        numeric, value, actual, _ = val
        origins.add(actual)
        if not numeric:
            report("semantic.macro.numeric_variable", "A macro numeric expression cannot use a variable", actual)
            bad = True
        return value

    def issue(code, message, expr):
        nonlocal bad
        term = _domain_term(expr)
        sites = (env[key][2] for ref in term.walk() if isinstance(ref, ast.LayerRef)
                 and (key := ascii_name_key(ref.name)) in env)
        report(code, message, _origin(sites, site) or site)
        bad = True

    value = constant_number(arg.expression, lookup=lookup, on_error=issue)
    return None if bad else (True, value, _origin(origins, site) or site,
                             format(value, ".17g") if value is not None else None)


class _Call(NamedTuple):
    node: object
    args: object
    region: object
    targets: list
    dependent: bool
    path: object


def _immutable_headers(statements, definitions):
    headers = {}
    for node in ast.Program(statements=statements).walk():
        if isinstance(node, ast.IfDef):
            headers[id(node)] = node
        elif (isinstance(node, (ast.Define, ast.Include, ast.ErrorNode))
              or isinstance(node, (ast.EncryptedBlock, ast.TvfScript)) and node.parse_status not in {"literal", "plaintext"}
              or isinstance(node, ast.MacroCall) and node.name.upper() not in definitions
              or isinstance(node, ast.Device) and node.cmacro and node.cmacro.upper() not in definitions
              or isinstance(node, ast.Directive) and (node.keywords[:1] == ["#UNDEFINE"]
                  or node.keywords[:2] in (["#PRAGMA","ENV"], ["#PRAGMA","DEFENV"]))):
            return None
    return headers


class MacroConditions:
    """Use invocation-time tests for macros when the input cannot change them."""

    def __init__(self, statements, table):
        self.guards = table.guards
        self.headers = _immutable_headers(statements, table.macro_definitions)

    def arm(self, base, header, side, env):
        if self.headers is None:
            return self.guards.arm(base, id(header), side)
        name, value = header.name, header.value
        arg = env.get(ascii_name_key(name))
        if arg and arg[3]:
            name = arg[3]
            if len(name) >= 2 and name[0] in "'\"" and name[-1] == name[0]:
                name = name[1:-1]
        arg = env.get(ascii_name_key(value)) if value else None
        if arg and arg[3]:
            value = arg[3]
        return immutable_arm(base, header, side, name, value)

    def join(self, base, path, env, inherited=()):
        if self.headers is None or any(key not in self.headers or key not in self.guards.tests for key, _ in path):
            owner = self.guards.resolve(path)
            return intersection(base, owner) if owner is not None else None
        for key, yes in sorted(path.difference(inherited), key=lambda p: self.guards.tests[p[0]][0]):
            base = self.arm(base, self.headers[key], yes, env)
            if base is None:
                break
        return base


class NumericCalls:
    """Only visit invocation paths that can feed a formal into a numeric expression."""
    LIMIT = 65536

    def __init__(self):
        self.calls = defaultdict(list)
        self.needed = set()

    def record(self, node, name, owner, path, dependent):
        self.calls[owner].append((node, name.upper(), path, dependent))
        if dependent:
            self.needed.add(owner)

    def finish(self, v, statements):
        if not self.needed:
            return
        table = v.symbol_table
        guards = table.guards
        conditions = MacroConditions(statements, table)
        join = conditions.join
        parents, prepared = defaultdict(set), defaultdict(list)
        declaration = {d: path for defs in table.macro_definitions.values() for path, d in defs}

        for owner, rows in self.calls.items():
            for node, name, path, dependent in rows:
                region = join(guards.root, declaration[owner] if conditions.headers is not None and owner in declaration else path, {})
                if region is None:
                    continue
                device = isinstance(node, ast.Device)
                args = node._cmacro_sites if device else node.arguments
                targets = []
                for guard, d in table.macro_definitions.get(name, ()):
                    r = join(guards.root, guard, {})
                    if (r is not None and compatible(r, region)
                        and (len(args) == len(d.params) or device and len(args) >= len(d.params))
                        and distinct_params(d)):
                        targets.append((d, r))
                        if owner is not None:
                            parents[d].add(owner)
                prepared[owner].append(_Call(node, args, region, targets, dependent, path))
        work = list(self.needed)
        while work:
            for owner in parents[work.pop()]:
                if owner not in self.needed:
                    self.needed.add(owner)
                    work.append(owner)
        enabled = {r for p in v.fmacro_enable_paths if (r := join(guards.root, p, {})) is not None}
        for root in prepared[None]:
            if not any(d in self.needed for d, _ in root.targets):
                continue
            pending = [("use", root, {}, root.region, ())]
            findings, visited, active, count = {}, set(), set(), 0
            while pending:
                task, row, env, base, inherited = pending.pop()
                if task == "leave":
                    active.remove(row)
                    continue
                if task == "enter":
                    key = row, env, base
                    if row in active or key in visited:
                        continue
                    visited.add(key)
                    active.add(row)
                    pending.append(("leave", row, None, None, ()))
                    frame = dict(zip(row.params, env))
                    pending.extend(("use", child, frame, base, declaration[row]) for child in reversed(prepared[row]))
                    continue
                node, args, use, targets, dependent, path = row
                region = join(base, path, env, inherited) if active else use
                if region is None or not (dependent or any(d in self.needed for d, _ in targets)):
                    continue
                function = isinstance(node, ast.MacroCall) and node.kind == "FMACRO"
                regions = [r for g in enabled if (r := intersection(region, g)) is not None] if function else [region]
                if not regions:
                    continue
                count += 1
                if count > self.LIMIT:
                    v.warning("semantic.macro.numeric_limit", "Macro numeric validation limit reached", root.node)
                    break
                def report(code, message, site):
                    findings.setdefault((code, message, site), set()).update(regions)
                values = tuple(_bind(a, env, root.node if active else None, report) for a in args)
                if None in values:
                    continue
                for d, guard in reversed(targets):
                    if d not in self.needed or d in active:
                        continue
                    bindings = values[:len(d.params)]
                    for arm in regions:
                        r = intersection(arm, guard)
                        if r is None or any(other is not d and compatible(g, r) for other, g in targets):
                            continue
                        pending.append(("enter", d, bindings, r, ()))
            for (code, message, site), regions in findings.items():
                (v.error if coverage(regions, root.region) == 2 else v.warning)(code, message, site)
