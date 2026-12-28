"""Shared conditional reachability for semantic validation."""

from itertools import tee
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
_COVERAGE_SPLITS = 8


class _Test(NamedTuple):
    name: str
    value: str | None
    kind: int  # 1: defined, 2: literal, 3: regex, 4: other, 5: local, 6/7: false/true
    epoch: int
    version: int
    # Flat controller identity and the result on each arm, never a chain of tests.
    binding: tuple | None = None


def _test(n, epoch, version):
    return _test_parts(n.name, n.value, n.directive, epoch, version)


def _test_parts(name, value, directive, epoch, version):
    name = control_key(name)
    if (value and name != "CALIBRE_VERSION" and directive != "#IFDEF_EXP" and len(value) >= 2 and value[0] in "'\""
            and value[-1] == value[0] and not any(c in value[1:-1] for c in (value[0], "\\"))):
        value = value[1:-1]
        quoted = True
    else:
        quoted = False
    if value is None:
        kind = 1
    elif directive == "#IFDEF_EXP":
        kind = 3
    elif name != "CALIBRE_VERSION" and (quoted or all(c.isascii() and (c.isalnum() or c in "_.-$") for c in value)):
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
    if q.binding and q.binding[0] == p[:5]:
        return q.binding[1][side]
    if p.binding and p.binding[0] == q[:5]:
        # If one arm forces the opposite result, only the other arm is possible.
        for arm, result in enumerate(p.binding[1]):
            if result is not None and result != side:
                return not arm
    if p.name != q.name or p.epoch != q.epoch or p.version != q.version:
        return None
    if p.kind == q.kind and p.value == q.value:
        return side
    if p.kind == 1 and not side:
        return False
    if side and q.kind == 1:
        return True
    if side and p.kind == q.kind == 2:
        return False
    return None


def _known(region, test, within=None):
    if test.kind in (6, 7):
        return test.kind == 7
    choices = region.choices
    if test in choices:
        return choices[test]
    for p, side in choices.items():
        result = _consequence(p, side, test)
        if result is not None:
            return result
    while region is not None:
        if region.implied:
            for p, side in region.implied.items():
                result = _consequence(p, side, test)
                if result is not None:
                    return result
        region = region.parent
    return _known(within, test) if within is not None else None


class Branch:
    __slots__ = ("parent", "test", "side", "arms", "choices", "opposite", "implied")

    def __init__(self, parent=None, test=None, side=None):
        self.parent, self.test, self.side = parent, test, side
        self.arms = {}
        self.opposite = None
        self.implied = None
        self.choices = {**parent.choices, test: side} if parent is not None else {}

    def arm(self, test, value):
        known = _known(self, test)
        if known is not None:
            return self if known == value else None
        key = test, value
        if key not in self.arms:
            child = self.arms[key] = Branch(self, test, value)
            child.opposite = self.arms.get((test, not value))
            if child.opposite is not None:
                child.opposite.opposite = child
        return self.arms[key]


def compatible(owner, query):
    return all(_known(query, p) != (not side) for p, side in owner.choices.items())


def guaranteed(owner, query):
    return all(_known(query, p) == side for p, side in owner.choices.items())


def intersection(query, owner):
    for test, side in owner.choices.items():
        query = query.arm(test, side)
        if query is None:
            break
    return query


def split_query(query, owner):
    """Read-only refinements for an undecided condition in a compatible owner."""
    test = next(p for p in owner.choices if _known(query, p) is None)
    return _split_test(query, test)


def _split_test(query, test):
    left, right = Branch(query, test, False), Branch(query, test, True)
    left.opposite, right.opposite = right, left
    return left, right


def coverage(owners, query, *, within=None):
    # Keep one-shot inputs lazy on the common early-return path.
    stream, replay = tee(owners) if iter(owners) is owners else (owners, owners)
    level = _coverage_pass(stream, query, within)
    if level is not None:
        return level
    if iter(replay) is replay:
        replay = tuple(replay)

    # One budget for the entire proof, not per branch. Only upgrade a
    # possible overlap if every refinement proves exhaustive coverage.
    pending = [query]
    for _ in range(_COVERAGE_SPLITS):
        region = pending.pop()
        pivot = _coverage_pivot(replay, region, within)
        if pivot is None:
            return 1
        for arm in _split_test(region, pivot):
            level = _coverage_pass(replay, arm, within)
            if level is None:
                pending.append(arm)
            elif level != 2:
                return 1
        if not pending:
            return 2
    return 1


def _coverage_pivot(owners, query, within):
    # Favor a short path; break ties independently of set/list iteration order.
    pivot = key = None
    for owner in owners:
        depth = len(owner.choices)
        if key and depth > key[0]:
            continue
        if not compatible(owner, query) or (within is not None and not compatible(owner, within)):
            continue
        test = next((p for p in owner.choices if _known(query, p, within) is None), None)
        if test is not None:
            rank = (depth, test.name, test.kind, test.value or "", test.epoch, test.version)
            if key is None or rank < key:
                pivot, key = test, rank
    return pivot


def _coverage_pass(owners, query, within):
    # First prove whole subtrees (any depth). Six remaining logical tests
    # fit in one truth mask, even if different donors nest them differently.
    proved, bits = set(), {}
    possible, covered, allowed = False, 0, _ALL
    for owner in owners:
        if not compatible(owner, query) or (within is not None and not compatible(owner, within)):
            continue
        possible = True
        r = owner
        while r not in proved:
            if r.parent is None:
                return 2
            proved.add(r)
            if _known(query, r.test, within) != r.side and r.opposite not in proved:
                break
            r = r.parent
        if bits is None:
            continue
        clause = _ALL
        for p, side in owner.choices.items():
            if _known(query, p, within) is not None:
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
    if bits is None:
        return None
    return 2 if covered & allowed == allowed else int(possible)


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
        if _known(owner, left) == sign:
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

    def __init__(self, epoch=0, params=()):
        self.versions = {None: epoch}
        self.facts = {}
        self.log = []
        self.depth = 0
        self.opaque = False
        self.params = {p.translate(_ASCII_CASE) for p in params}
        self.calls = []

    def change(self, name, serial):
        if self.depth:
            self.log.append((name, self.versions.get(name, 0)))
        self.versions[name] = serial

    def assign(self, name, serial, owner, node=None):
        self.change(name, serial)
        if name not in ("", "$"):
            key = self.versions[None], name
            history = self.facts[key][1] if key in self.facts else []
            if owner.parent is None:
                history.clear()
            history.append((owner, node))
            self.facts[key] = serial, history

    def invalidate(self, serial):
        self.opaque = True
        self.change(None, serial)

    def rewind(self, mark, changed):
        while len(self.log) > mark:
            name, old = self.log.pop()
            self.versions[name] = old
            changed.add(name)


_COMPOSITE = (ast.DRCOp, ast.BinaryOp, ast.UnaryOp, ast.ConstrainedExpr, ast.BracketExpr, ast.FuncCall,
              ast.MacroCall, ast.MacroNumericArgument,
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
    # Process calls in expression positions through the same effect analysis
    # as standalone calls. Their arguments are visited by the call handler.
    pending = [root]
    while pending:
        n = pending.pop()
        if isinstance(n, (list, tuple)):
            pending.extend(reversed(n))
        elif isinstance(n, ast.MacroCall):
            yield n
        elif isinstance(n, ast.DRCOp):
            if n.op in {"DFM RDB", "DFM RDB GDS", "DFM RDB OASIS"}:
                if n.modifiers and isinstance(n.modifiers[0], ast.RdbLayoutChoice):
                    yield n.modifiers[0].selector
                yield from (row for row in n.operands if isinstance(row, ast.IfDef))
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


def _macro_writes(definitions, call, region):
    """Trace fixed callees at invocation time. None means an unknown effect."""
    writes, active, done = set(), set(), set()
    pending = [(call, False)]
    while pending:
        current, finish = pending.pop()
        name = current.name.translate(_ASCII_CASE)
        key = (name, len(current.arguments))
        if finish:
            active.remove(key)
            done.add(key)
            continue
        if key in done:
            continue
        if key in active:
            return None
        active.add(key)
        pending.append((current, True))
        owners = set()
        for owner, arity, state in definitions.get(name, ()):
            if not compatible(owner, region):
                continue
            if state.opaque or arity != key[1]:
                return None
            owners.add(owner)
            for target in state.versions:
                if target is not None:
                    if target.lstrip("$").translate(_ASCII_CASE) in state.params:
                        return None
                    writes.add(target)
            for nested in state.calls:
                if nested.name.translate(_ASCII_CASE) in state.params:
                    return None
                pending.append((nested, False))
        if not owners or coverage(owners, region) != 2:
            return None
    return writes


def _assigned_truth(test, binding):
    if binding is None:  # A macro may write this name, but its value is unknown.
        return None
    if isinstance(binding, ast.Directive):  # #UNDEFINE
        return False
    if test.kind == 1:
        return True
    if binding.value is None:
        return False
    if test.kind == 2:
        value = _test_parts(test.name, binding.value, "#DEFINE", 0, 0)
        if value.kind == 2:
            return test.value == value.value
    return None


def _last_truth(test, history, query, default=None):
    """Only the last reachable assignment on each path determines the test."""
    covered, result = set(), None
    for owner, node in reversed(history):
        if owner in covered or not compatible(owner, query):
            continue
        truth = _assigned_truth(test, node)
        if truth is None or (result is not None and result != truth):
            if covered and coverage(covered, query, within=owner) == 2:
                continue  # Later writes shadow this one on all relevant paths.
            return None
        result = truth
        if guaranteed(owner, query):
            return result
        covered.add(owner)
    if not covered:
        return default
    if result == default or coverage(covered, query) == 2:
        return result
    return None


def source_presence(history, query):
    """The symbol table counts only definitions made in the source."""
    return _last_truth(_Test("", None, 1, 0, 0), history, query, default=False)


def _conditional_binding(test, history):
    owner, node = history[-1]
    if owner.parent is None:
        return test
    if owner.parent.parent is not None:
        # A nested write alone implies nothing about either guard. Try at
        # most two independent splits, without building a decision tree.
        if not 2 <= len(history) <= 8 or any(len(r.choices) > 2 for r, _ in history):
            return test
        for pivot in (owner.test, owner.parent.test):
            results = tuple(_last_truth(test, history, arm)
                            for arm in _split_test(owner.parent.parent, pivot))
            if results[0] != results[1]:
                return test._replace(binding=(pivot[:5], results))
        return test
    results = [None, None]
    results[owner.side] = _assigned_truth(test, node)
    if len(history) > 1:
        prior, value = history[-2]
        if prior is owner.opposite or prior.parent is None:
            results[not owner.side] = _assigned_truth(test, value)
    if results[0] == results[1]:
        return test
    return test._replace(binding=(owner.test[:5], tuple(results)))


def _bound_test(test, facts, query):
    if not facts or test.name == "CALIBRE_VERSION":
        return test
    serial, history = facts
    result = _last_truth(test, history, query)
    # A fork rewinds versions but retains both arms' writes for its join.
    # Do not export a sibling's newer facts to the restored version.
    if result is None:
        return _conditional_binding(test, history) if serial <= test.version else test
    # A contextual proof can also establish an earlier declaration's guard.
    # It is a consequence of the path, not another condition on its owners.
    if query.parent is not None and history[-1][0].parent is not None:
        if query.implied is None:
            query.implied = {}
        query.implied[test] = result
    return test._replace(kind=7 if result else 6)


class GuardIndex:
    """Predicate identities in source order, without evaluating external inputs."""

    def __init__(self, statements):
        self.root = Branch()
        self.tests = {}
        self._repeats = {}
        self._serial = 0
        self._paths = {frozenset(): self.root}
        state = global_state = _Bindings()
        definitions = {}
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
                test = _bound_test(test, state.facts.get((test.epoch, test.name)), parent)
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
                    state.invalidate(self._epoch())
                if n.body:
                    pending.append((iter(n.body), parent, state, unknown))
            elif isinstance(n, ast.MacroCall):
                if any(isinstance(arg, _COMPOSITE) for arg in n.arguments):
                    pending.append((_operation_controls(n.arguments), parent, state, False))
                if state is not global_state:
                    # A later definition can still affect the nested call.
                    state.calls.append(n)
                    state.change(None, self._epoch())
                elif (writes := _macro_writes(definitions, n, parent)) is None:
                    state.invalidate(self._epoch())
                else:
                    for name in writes:
                        state.assign(name, self._epoch(), parent)
            elif isinstance(n, (ast.Include, ast.ErrorNode)):
                state.invalidate(self._epoch())
            elif isinstance(n, ast.Define) or (
                    isinstance(n, ast.Directive) and n.keywords == ["#UNDEFINE"] and len(n.arguments) == 1):
                name = control_key(n.name if isinstance(n, ast.Define) else str(n.arguments[0]))
                if state is global_state:
                    state.assign(name, self._epoch(), parent, n)
                else:
                    state.change(name, self._epoch())
            elif isinstance(n, ast.Directive) and n.keywords[:2] == ["#PRAGMA", "ENV"]:
                state.invalidate(self._epoch())
            elif isinstance(n, ast.Directive) and n.keywords == ["MASK", "SVDB", "DIRECTORY"]:
                pending.append((iter(n.arguments), parent, state, False))
            elif isinstance(n, ast.DMacro):
                # A macro body is evaluated at invocation, not at its declaration.
                local = _Bindings(self._epoch(), n.params)
                if state is global_state:
                    definitions.setdefault(n.name.translate(_ASCII_CASE), []).append((parent, len(n.params), local))
                else:
                    state.opaque = True
                pending.append((iter(n.body), parent, local, False))
            elif isinstance(n, ast.Device):
                if n.programs:
                    pending.append((iter(n.programs), parent, state, False))
            elif isinstance(n, (ast.RuleCheckBlock, ast.PropertyBlock, ast.DfmSpec, ast.PercLoad)):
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
