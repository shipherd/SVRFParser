"""Shared conditional reachability for semantic validation."""

from typing import NamedTuple

from . import ast


def configuration_rows(statements, guards, region=None):
    """Yield global statements in expansion order; runtime IF arms are only possible."""
    pending = [(iter(statements), guards.root if region is None else region, True)]
    while pending:
        rows, r, certain = pending[-1]
        n = next(rows, None)
        if n is None:
            pending.pop()
        elif isinstance(n, ast.IfDef):
            for yes, body in ((False, n.else_body), (True, n.then_body)):
                if body and (arm := guards.arm(r, id(n), yes)) is not None:
                    pending.append((iter(body), arm, certain))
        elif isinstance(n, ast.IfExpr):
            if n.else_body:
                pending.append((iter(n.else_body), r, False))
            pending.extend((iter(body), r, False) for _, body in reversed(n.elseifs) if body)
            if n.then_body:
                pending.append((iter(n.then_body), r, False))
        elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)) and n.parse_status in {"literal", "plaintext"}:
            pending.append((iter(n.body), r, certain))
        else:
            yield n, r, certain

_ASCII_CASE = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
_ALL = (1 << 64) - 1
_MASKS = tuple(sum(1 << i for i in range(64) if i & (1 << bit)) for bit in range(6))


class _Test(NamedTuple):
    name: str
    value: str | None
    kind: int  # 1: defined, 2: simple literal, 3: expression, 4: other comparison
    epoch: int
    version: int


def _test(n, epoch, version):
    return _test_parts(n.name, n.value, n.directive, epoch, version)


def _test_parts(name, value, directive, epoch, version):
    name = control_key(name)
    if (value and name != "CALIBRE_VERSION" and directive != "#IFDEF_EXP" and len(value) >= 2 and value[0] in "'\""
            and value[-1] == value[0] and not any(c in value[1:-1] for c in (value[0], "\\", "$"))):
        value = value[1:-1]
        quoted = True
    else:
        quoted = False
    if value is None:
        kind = 1
    elif directive == "#IFDEF_EXP":
        kind = 3
    elif name != "CALIBRE_VERSION" and (quoted or all(c.isascii() and (c.isalnum() or c in "_.-") for c in value)):
        kind, value = 2, value.translate(_ASCII_CASE)
    else:
        kind = 4
    return _Test(name, value, kind, epoch, version)


def immutable_arm(region, header, yes, name, value):
    return region.arm(_test_parts(name, value, header.directive, 0, 0), yes != header.negated)


def control_key(name):
    return name if name.startswith("$") else name.translate(_ASCII_CASE)


def _consequence(p, side, q):
    if p == q:
        return side
    if p.name != q.name or p.epoch != q.epoch or p.version != q.version:
        return None
    if p.kind == 1 and not side:
        return False
    if side and q.kind == 1:
        return True
    if side and p.kind == q.kind == 2:
        return False
    return None


def _known(choices, test):
    if test in choices:
        return choices[test]
    for p, side in choices.items():
        result = _consequence(p, side, test)
        if result is not None:
            return result
    return None


class Branch:
    __slots__ = ("parent", "test", "side", "arms", "choices", "opposite")

    def __init__(self, parent=None, test=None, side=None):
        self.parent, self.test, self.side = parent, test, side
        self.arms = {}
        self.opposite = None
        self.choices = {**parent.choices, test: side} if parent is not None else {}

    def arm(self, test, value):
        known = _known(self.choices, test)
        if known is not None:
            return self if known == value else None
        key = test, value
        if key not in self.arms:
            child = self.arms[key] = Branch(self, test, value)
            child.opposite = self.arms.get((test, not value))
            if child.opposite is not None:
                child.opposite.opposite = child
        return self.arms[key]


def _compatible(owner, choices):
    return all(_known(choices, p) != (not side) for p, side in owner.choices.items())


def compatible(owner, query):
    return _compatible(owner, query.choices)


def guaranteed(owner, query):
    return all(_known(query.choices, p) == side for p, side in owner.choices.items())


def intersection(query, owner):
    for test, side in owner.choices.items():
        query = query.arm(test, side)
        if query is None:
            break
    return query


def split_query(query, owner):
    """Read-only refinements for an undecided condition in a compatible owner."""
    test = next(p for p in owner.choices if _known(query.choices, p) is None)
    left, right = Branch(query, test, False), Branch(query, test, True)
    left.opposite, right.opposite = right, left
    return left, right


def coverage(owners, query, *, within=None):
    # First prove whole subtrees (any depth). Six remaining logical tests
    # fit in one truth mask, even if different donors nest them differently.
    choices = query.choices if within is None else query.choices | within.choices
    proved, bits = set(), {}
    possible, covered, allowed = False, 0, _ALL
    for owner in owners:
        if not _compatible(owner, choices):
            continue
        possible = True
        r = owner
        while r not in proved:
            if r.parent is None:
                return 2
            proved.add(r)
            if _known(choices, r.test) != r.side and r.opposite not in proved:
                break
            r = r.parent
        if bits is None:
            continue
        clause = _ALL
        for p, side in owner.choices.items():
            if _known(choices, p) is not None:
                continue
            if p not in bits:
                if len(bits) == len(_MASKS):
                    bits = None
                    break
                mask = _MASKS[len(bits)]
                for q, old in bits.items():
                    for src, dst, a, b in ((p, q, mask, old), (q, p, old, mask)):
                        for sign in (False, True):
                            implied = _consequence(src, sign, dst)
                            if implied is not None:
                                allowed &= ~((a if sign else ~a) & (~b if implied else b))
                bits[p] = mask
            clause &= bits[p] if side else ~bits[p]
        else:
            covered |= clause
    return 2 if bits is not None and covered & allowed == allowed else int(possible)


def coverage_excluding(owners, excluded, query):
    """Coverage of the owner regions outside the excluded configurations."""
    enabled = coverage(owners, query)
    if not enabled or not excluded:
        return enabled
    blocked = coverage(excluded, query)
    if blocked == 0:
        return enabled
    if blocked == 2:
        return 0
    return int(any(compatible(owner, query) and coverage(excluded, query, within=owner) != 2
                   for owner in owners))


def witnessed(query, owner):
    """Can extra assumptions coexist with this use, without guessing at a mutation or regex intersection?"""
    extra = []
    for left, sign in query.choices.items():
        if _known(owner.choices, left) == sign:
            continue
        for pairs in (owner.choices.items(), extra):
            for right, other in pairs:
                if left.epoch != right.epoch:
                    return False
                if left.name != right.name:
                    continue
                if left.version != right.version:
                    return False
                forward, back = _consequence(left, sign, right), _consequence(right, other, left)
                if forward is not None and forward != other or back is not None and back != sign:
                    return False
                if forward is None and back is None and not (left.kind == right.kind == 2 and not sign and not other):
                    return False
        extra.append((left, sign))
    return True


class _Bindings:
    """Roll back only names changed in an alternative, not the whole environment."""

    def __init__(self, epoch=0):
        self.versions = {None: epoch}
        self.log = []
        self.depth = 0

    def change(self, name, serial):
        if self.depth:
            self.log.append((name, self.versions.get(name, 0)))
        self.versions[name] = serial

    def rewind(self, mark, changed):
        while len(self.log) > mark:
            name, old = self.log.pop()
            self.versions[name] = old
            changed.add(name)


_COMPOSITE = (ast.DRCOp, ast.BinaryOp, ast.UnaryOp, ast.ConstrainedExpr, ast.BracketExpr, ast.FuncCall,
              ast.Constraint, ast.VoltageOption, ast.VoltageLayer, ast.VoltageParameters, ast.GeometryOption,
              ast.EdgeDirectedLayer, ast.SizeRestriction)


def guarded_fields(items, guards, query):
    stack = [(iter(items), query)]
    while stack:
        stream, region = stack[-1]
        m = next(stream, None)
        if m is None:
            stack.pop()
        elif isinstance(m, ast.IfDef):
            for yes, body in ((False, m.else_body), (True, m.then_body)):
                if body and (arm := guards.arm(region, id(m), yes)) is not None:
                    stack.append((iter(body), arm))
        else:
            yield m, region


def _operation_controls(root):
    # Only controls owned by an operation enter the preprocessor index here.
    # Macro calls used as operands are not standalone preprocessor barriers.
    pending = [root]
    while pending:
        n = pending.pop()
        if isinstance(n, (list, tuple)):
            pending.extend(reversed(n))
        elif isinstance(n, ast.DRCOp):
            if n.op.startswith("DFM DV") or n.op in {"DFM MEASURE", "TDDRC", "OFFGRID DIRECTIONAL"}:
                yield from (m for m in n.modifiers if isinstance(m, ast.IfDef))
            pending.extend((n.modifiers, n.constraints, n.operands))
        elif isinstance(n, ast.BinaryOp):
            pending.extend((n.right, n.left))
        elif isinstance(n, ast.UnaryOp):
            pending.append(n.operand)
        elif isinstance(n, (ast.DfmPropertyDefinition,ast.AnalyzeFormula)):
            pending.append(n.expression)
        elif isinstance(n, ast.DfmSelectClause):
            pending.append(n.properties)
        elif isinstance(n, ast.DfmFormulaChoice):
            yield n
        elif isinstance(n, ast.GeometryOption):
            yield from (f for f in n.arguments if isinstance(f, ast.IfDef))
            pending.append(n.arguments)
        elif isinstance(n, _COMPOSITE):
            pending.extend(value for _, value in n.iter_fields())


class GuardIndex:
    """Predicate identities in source order, without evaluating external inputs."""

    def __init__(self, statements):
        self.root = Branch()
        self.tests = {}
        self._repeats = {}
        self._serial = 0
        self._paths = {frozenset(): self.root}
        state = _Bindings()
        pending = [(iter(statements), self.root, state, False)]
        while pending:
            stream, parent, state, barrier = pending[-1]
            if stream is None:
                mark, changed, finish = barrier
                pending.pop()
                state.rewind(mark, changed)
                if finish:
                    state.depth -= 1
                    for name in changed:
                        state.change(name, self._epoch())
                continue
            item = next(stream, None)
            if item is None:
                pending.pop()
                if barrier:
                    state.change(None, self._epoch())
                continue
            n = item[0] if isinstance(item, tuple) else item
            if isinstance(n, ast.IfDef):
                test = _test(n, state.versions[None], state.versions.get(control_key(n.name), 0))
                if id(n) not in self.tests:
                    self.tests[id(n)] = len(self.tests), test, n.negated
                else:
                    self._repeats[id(n), parent] = test
                tasks = []
                for yes, body in ((True, n.then_body), (False, n.else_body)):
                    child = parent.arm(test, yes != n.negated)
                    if child is not None:
                        tasks.append((iter(body), child, state, False))
                if len(tasks) == 2:
                    mark, changed = len(state.log), set()
                    state.depth += 1
                    tasks.insert(1, (None, None, state, (mark, changed, False)))
                    tasks.append((None, None, state, (mark, changed, True)))
                if isinstance(n, ast.GridDirectionChoice):
                    tasks.append((iter(n.rows), parent, state, False))
                pending.extend(reversed(tasks))
            elif isinstance(n, (ast.EncryptedBlock, ast.TvfScript)):
                unknown = n.parse_status not in {"plaintext", "literal"}
                if unknown:
                    state.change(None, self._epoch())
                if n.body:
                    pending.append((iter(n.body), parent, state, unknown))
            elif isinstance(n, (ast.Include, ast.MacroCall, ast.ErrorNode)):
                state.change(None, self._epoch())
            elif isinstance(n, ast.Define):
                name = control_key(n.name)
                state.change(name, self._epoch())
            elif isinstance(n, ast.Directive) and n.keywords == ["#UNDEFINE"] and len(n.arguments) == 1:
                name = control_key(str(n.arguments[0]))
                state.change(name, self._epoch())
            elif isinstance(n, ast.Directive) and n.keywords[:2] == ["#PRAGMA", "ENV"]:
                state.change(None, self._epoch())
            elif isinstance(n, ast.Directive) and n.keywords == ["MASK", "SVDB", "DIRECTORY"]:
                pending.append((iter(n.arguments), parent, state, False))
            elif isinstance(n, ast.DMacro):
                # A macro body is evaluated at invocation, not at its declaration.
                pending.append((iter(n.body), parent, _Bindings(self._epoch()), False))
            elif isinstance(n, (ast.RuleCheckBlock, ast.PropertyBlock, ast.DfmSpec)):
                if n.body:
                    pending.append((iter(n.body), parent, state, False))
            elif isinstance(n, _COMPOSITE) or isinstance(n, ast.LayerAssignment):
                expr = n.expression if isinstance(n, ast.LayerAssignment) else n
                if isinstance(expr, _COMPOSITE):
                    pending.append((_operation_controls(expr), parent, state, False))
            elif isinstance(n, ast.IfExpr):
                for body in reversed([n.then_body, *(b for _, b in n.elseifs), n.else_body]):
                    if body:
                        pending.append((iter(body), parent, state, False))

    def _epoch(self):
        self._serial += 1
        return self._serial

    def arm(self, parent, key, yes):
        if parent is None:
            return None
        entry = self.tests.get(key)
        if entry is None:
            # A condition in an unindexed expression is local to its occurrence.
            return parent.arm(_Test("", None, 5, -1, key), yes)
        _, test, negated = entry
        if self._repeats:
            test = self._repeats.get((key, parent), test)
        return parent.arm(test, yes != negated)

    def resolve(self, path):
        path = frozenset(path)
        if path not in self._paths:
            region = self.root
            for key, yes in sorted(path, key=lambda item: self.tests.get(item[0], (item[0],))[0]):
                region = self.arm(region, key, yes)
            self._paths[path] = region
        return self._paths[path]
