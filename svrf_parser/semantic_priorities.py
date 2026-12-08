"""Guarded equations for hard and soft connectivity priority, without layout extraction."""

from collections import defaultdict
from dataclasses import dataclass

from .preprocessor_guards import compatible, coverage, guaranteed, split_query, witnessed


_ROLE, _CHAIN, _CONTACT = 1, 2, 4
_ISSUES = (
    (_ROLE, "lower_role", "A soft lower layer cannot also be a hard-connect layer or a soft contact"),
    (_CHAIN, "chain_priority", "Soft connections assign incompatible priorities to this layer"),
    (_CONTACT, "contact_priority", "This contact is shared by incompatible connectivity priorities"),
)


class _Ranks:
    """A parent link proves a level difference, possibly using an undecided guard."""

    def __init__(self, n):
        self.parent = list(range(n))
        self.size = [1]*n
        self.delta = [0]*n
        self.proof = [None]*n

    def find(self, k):
        level = depth = 0
        choice = None
        while self.parent[k] != k:
            level += self.delta[k]
            depth += 1
            choice = choice or self.proof[k]
            k = self.parent[k]
        return k, level, depth, choice

    def require(self, a, b, step, guard=None):
        """None: accepted; False: inconsistent; a guard: refine that part of the proof."""
        x, da, ha, pa = self.find(a)
        y, db, hb, pb = self.find(b)
        diff = step + da - db
        if x != y:
            if y == 0 or x and self.size[x] < self.size[y]:
                x, y, diff = y, x, -diff
            self.parent[y], self.delta[y], self.proof[y] = x, diff, guard or pa or pb
            self.size[x] += self.size[y]
        elif diff:
            # Above the common ancestor both offsets cancel. A guard from
            # that shared suffix cannot explain this contradiction.
            while a != b:
                if ha >= hb:
                    if self.proof[a] is not None:
                        return self.proof[a]
                    a, ha = self.parent[a], ha-1
                else:
                    if self.proof[b] is not None:
                        return self.proof[b]
                    b, hb = self.parent[b], hb-1
            return False
        return None


@dataclass(slots=True)
class _Use:
    row: object
    site: object
    owner: object
    layer: int
    upper: int | None
    soft: bool
    via: bool
    failed: int = 0
    passed: int = 0

    def apply(self, ranks, guard):
        k = self.layer
        bad = ranks.require(0, k+2, int(self.soft and not self.via), guard)
        mask = _ROLE if bad is not None else 0
        pivot = bad or None
        if not mask and (not self.soft or not self.via) and self.upper is not None:
            bad = ranks.require(self.upper, k, int(self.soft), guard)
            if bad is not None:
                mask |= _CHAIN
                pivot = pivot or bad
        if self.via and (not self.soft or not mask) and self.upper is not None:
            bad = ranks.require(self.upper, k+1, 1, guard)
            if bad is not None:
                mask |= _CONTACT
                pivot = pivot or bad
        return mask, pivot


def _solve(count, aliases, uses, root):
    # Start with every compatible equation. A consistent graph stays consistent
    # when narrowed; a contradiction only needs a split on its own proof.
    def visit(query, start, stop, target, budget, depth):
        ranks = _Ranks(1 + 3*count)
        states = {root: 2, query: 2}
        for a, b, owners in aliases:
            state = 2 if owners is None else coverage(owners, query)
            if state:
                pivot = next(r for r in owners if compatible(r, query) and not guaranteed(r, query)) if state == 1 else None
                for field in range(3):
                    ranks.require(a+field, b+field, 0, pivot)
        for i, u in enumerate(uses):
            if i == stop:
                break
            owner = u.owner
            if owner not in states:
                states[owner] = 2 if guaranteed(owner, query) else int(compatible(owner, query))
            if not states[owner]:
                continue
            mask, pivot = u.apply(ranks, owner if states[owner] == 1 else None)
            if i < start:
                continue
            if pivot:
                if target is None:
                    # Start under the actual guard of each remaining use. A
                    # deeply nested but shared condition needs no Boolean splits.
                    ends = {}
                    for j in range(i, stop):
                        ends[uses[j].owner] = j+1
                    for owner, end in ends.items():
                        visit(owner, i, end, owner, [128], 0)
                elif budget[0] and depth < 32:
                    budget[0] -= 1
                    a, b = split_query(query, pivot)
                    visit(a, i, stop, target, budget, depth+1)
                    visit(b, i, stop, target, budget, depth+1)
                else:
                    # No hard error may rely on an unexplored configuration.
                    for rest in uses[i:stop]:
                        if rest.owner is target:
                            rest.passed |= 7
                return
            if target is not None and owner is not target:
                continue
            if mask and not witnessed(query, owner):
                mask = 0
            u.failed |= mask
            u.passed |= 7 ^ mask
    visit(root, 0, len(uses), None, None, 0)


class PriorityNetwork:
    def __init__(self, layers, soft_names):
        self.root = layers.root
        self.ids = {k: i for i, k in enumerate(soft_names, 1)}
        work = list(self.ids)
        while work:
            for other, _, _ in layers.edges.get(work.pop(), ()):
                if other not in self.ids:
                    self.ids[other] = len(self.ids)+1
                    work.append(other)
        self.aliases = {}
        for a, b, guard in layers.aliases:
            x, y = self.ids.get(layers.find(a)), self.ids.get(layers.find(b))
            if x and y and x != y:
                self.aliases.setdefault((min(x, y), max(x, y)), (x, y, []))[2].append(guard)
        self.uses, self.grounded = [], set()

    def row(self, node, region, keys):
        upper = self.ids.get(keys[0]) if node.soft else 0
        for i in range(int(node.soft), len(keys)):
            k = self.ids.get(keys[i])
            if k is None:
                continue
            via = i == len(node.layers)
            site = node.via_site() if via else node.layer_site(i)
            self.uses.append(_Use(node, site, region, k, upper, node.soft, via))
            if not node.soft and region is self.root:
                self.grounded.add(k)

    def report(self, validator):
        # Partition before splitting guards. Sharing a known hard upper (level
        # zero) is not a dependency between otherwise unrelated soft networks.
        links = defaultdict(list)
        def link(a, b):
            links[a].append(b)
            links[b].append(a)
        for a, b in self.aliases:
            link(a, b)
        for u in self.uses:
            if u.upper in self.grounded:
                u.upper = 0
            if u.upper:
                link(u.layer, u.upper)
        part, local, sizes = {}, {}, []
        for k in self.ids.values():
            if k in part:
                continue
            p, n, work = len(sizes), 0, [k]
            part[k] = p
            while work:
                a = work.pop()
                local[a] = 1+3*n
                n += 1
                for b in links.get(a, ()):
                    if b not in part:
                        part[b] = p
                        work.append(b)
            sizes.append(n)
        aliases, uses = defaultdict(list), defaultdict(list)
        for a, b, owners in self.aliases.values():
            owners = None if coverage(owners, self.root) == 2 else owners
            aliases[part[a]].append((local[a], local[b], owners))
        for u in self.uses:
            uses[part[u.layer]].append(u)
            u.layer = local[u.layer]
            if u.upper:
                u.upper = local[u.upper]
        for p, rows in uses.items():
            _solve(sizes[p], aliases[p], rows, self.root)

        findings = {}
        for u in self.uses:
            if not u.failed:
                continue
            row = findings.setdefault(u.row, {})
            for bit, _, _ in _ISSUES:
                if u.failed & bit:
                    definite = not (u.passed & bit)
                    if bit not in row or definite and not row[bit][0]:
                        row[bit] = definite, u.site
        for row in findings.values():
            for bit, code, message in _ISSUES:
                if bit in row:
                    definite, site = row[bit]
                    if definite:
                        validator.error("semantic.connect."+code, message, site)
                    else:
                        validator.warning("semantic.connect.conditional_"+code, "On compatible branches: "+message, site)
