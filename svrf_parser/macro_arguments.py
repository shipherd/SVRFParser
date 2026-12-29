"""Numeric contracts for actual macro arguments, distinct from variable expressions."""

from collections import defaultdict
from typing import NamedTuple

from . import ast
from .name_syntax import ascii_name_key
from .numeric_expression import constant_number
from .preprocessor_guards import compatible, coverage, immutable_arm, intersection


def signed_literal(node):
    return (isinstance(node, ast.UnaryOp) and node.op in {"+", "-"}
            and isinstance(node.operand, ast.NumberLiteral)
            and not (node.operand.source_text or "").startswith("("))


def check_arguments(validator, node, scope):
    owner = scope.macro_owner
    args = node.cmacro_args if isinstance(node, ast.Device) else node.arguments
    params = owner.params if owner is not None else ()
    dependent = False
    asserted = ()
    if owner is None and isinstance(node, ast.MacroCall) and node.kind == "CMACRO":
        defs = validator.symbol_table.macro_definitions.get(node.name.upper(), ())
        if len(defs) == 1 and not defs[0][0] and len(args) == len(defs[0][1].params):
            from .dfm_assert import validate_call
            asserted = validate_call(validator, defs[0][1], node, scope)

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
        elif (isinstance(arg, ast.AstNode) and not isinstance(arg, (ast.LayerRef, ast.StringLiteral, ast.NumberLiteral))
              and not signed_literal(arg)):
            validator.error("semantic.macro.argument_expression", "Enclose a macro numeric expression in parentheses", arg)
    return dependent


def _bind(arg, env, root, report):
    """Return (is numeric, known value, diagnostic origin), or None for an invalid expression."""
    site = root or arg
    if isinstance(arg, ast.LayerRef):
        return env.get(ascii_name_key(arg.name), (False, None, site, arg.source_text or arg.name))
    if not isinstance(arg, ast.MacroNumericArgument):
        if isinstance(arg, ast.NumberLiteral) or signed_literal(arg):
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
        term = expr.right if isinstance(expr, ast.BinaryOp) and expr.op in {"/", "%"} else expr
        sites = {env[key][2] for ref in term.walk() if isinstance(ref, ast.LayerRef)
                 and (key := ascii_name_key(ref.name)) in env}
        report(code, message, next(iter(sites)) if len(sites) == 1 else site)
        bad = True

    value = constant_number(arg.expression, lookup=lookup, on_error=issue)
    return None if bad else (True, value, next(iter(origins)) if len(origins) == 1 else site,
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
                        and len(set(d.params)) == len(d.params)):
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
