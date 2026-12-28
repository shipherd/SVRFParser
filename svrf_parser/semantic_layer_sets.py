"""Compare original layer sets at extraction operands, not at their declarations."""

from . import ast
from .name_syntax import ascii_name_key, connect_layer_key, in_layer_range, original_layer_key
from .preprocessor_guards import compatible, coverage, guaranteed, split_query


_MESSAGES = (("set_member", "An extraction input and an original layer set containing it are both used"),
             ("set_overlap", "Distinct original layer sets used for extraction share a member"))


def _set_key(value, site=None):
    key = original_layer_key(value) if site is None else connect_layer_key(value, site)
    # Keep literal * and ? for forward references. Only a matching LAYER can bind them.
    if key is None and isinstance(value, str) and value and "$" not in value:
        return False, ascii_name_key(value)
    return key


def _operands(n):
    if isinstance(n, ast.Directive):
        for i, value in enumerate(n.arguments):
            yield _set_key(value), n.argument_site(i)
    else:
        fields = n.layers if isinstance(n, ast.Connect) else (n.layer, n.net)
        items = [(v, n.layer_site(i)) for i, v in enumerate(fields)]
        if isinstance(n, ast.Connect) and n.via_layer is not None:
            items.insert(len(items) if n._via_index is None else n._via_index, (n.via_layer, n.via_site()))
        for v, site in items:
            yield _set_key(v, site), site


def _conflict(a, b):
    # The inverse index has already established at least one common number.
    if a[0] != b[0]:
        return 0
    if a[0] and ((a[2] and not b[1] <= a[1]) or (b[2] and not a[1] <= b[1])):
        return 1
    return None


class OriginalLayerSets:
    def __init__(self, root):
        self.root = root
        self.defs, self.uniform, self.uses = {}, {}, []
        self.stable, self.cached = {}, {}
        self.owners, self.by_number = {}, {}

    def define(self, n, region):
        key = _set_key(n.name)
        if key is not None:
            self.defs.setdefault(key, []).append((region, tuple(map(_set_key, n.numbers))))

    def _resolve(self, key, query):
        pending = [(key, True, False)]
        active, done, numbers = set(), set(), set()
        is_set, complete, stable, choice = None, True, True, None
        while pending:
            k, head, leaving = pending.pop()
            if leaving:
                active.remove(k)
                done.add(k)
            elif k is None or k in active:
                complete = False
            elif k in done:
                continue
            elif k[0]:
                if in_layer_range(k[1]):
                    numbers.add(k[1])
                    if head:
                        is_set = False
                else:
                    complete = False
            else:
                definition = None
                defs = self.defs.get(k, ())
                if k in self.uniform:
                    paths = self.uniform[k]
                    stable = False
                    status = coverage(paths, query)
                    if status == 2:
                        definition = defs[0][1]
                    elif status:
                        choice = choice or next(g for g in paths if compatible(g, query) and not guaranteed(g, query))
                    defs = ()
                for g, args in defs:
                    if g is not self.root:
                        stable = False
                        if not compatible(g, query):
                            continue
                        if not guaranteed(g, query):
                            choice = choice or g
                            definition = None
                            break
                    if definition is not None:
                        definition = ()  # Multiple active declarations are not a unique binding.
                        break
                    definition = args
                if not definition:
                    complete = False
                    continue
                if head and len(definition) > 1:
                    is_set = True
                active.add(k)
                pending.append((k, False, True))
                pending.extend((v, head and len(definition) == 1, False) for v in reversed(definition))
        return (is_set, frozenset(numbers), complete), choice, stable

    def variants(self, key, region):
        if key in self.stable:
            return ((self.stable[key], region),)
        if (key, region) not in self.cached:
            out, todo, budget = [], [(region, 0)], 128
            while todo:
                g, depth = todo.pop()
                shape, choice, stable = self._resolve(key, g)
                if stable:
                    self.stable[key] = shape
                    return ((shape, region),)
                if choice is None:
                    out.append((shape, g))
                elif budget and depth < 32:
                    budget -= 1
                    left, right = split_query(g, choice)
                    todo.extend(((right, depth+1), (left, depth+1)))
                else:
                    out.append((shape, g))  # Unresolved tails do not erase known members.
            self.cached[key, region] = out
        return self.cached[key, region]

    def check(self, validator, key, region, site):
        variants = self.variants(key, region)
        states = [[], []]
        for shape, g in variants:
            owners = [set(), set()]
            seen = set()
            for member in shape[1]:
                for prior in self.by_number.get(member, ()):
                    if prior not in seen:
                        seen.add(prior)
                        kind = _conflict(shape, prior)
                        if kind is not None:
                            owners[kind].update(self.owners[prior])
            for i in range(2):
                states[i].append(coverage(owners[i], g))
        for (code, msg), values in zip(_MESSAGES, states):
            if all(x == 2 for x in values):
                validator.error("semantic.connect."+code, msg, site)
            elif any(values):
                validator.warning("semantic.connect.conditional_"+code, "On some configurations: "+msg, site)
        for shape, g in variants:
            if shape[0] is None or not shape[1]:
                continue
            if shape not in self.owners:
                self.owners[shape] = set()
                for member in shape[1]:
                    self.by_number.setdefault(member, []).append(shape)
            owners = self.owners[shape]
            if self.root not in owners:
                if g is self.root:
                    owners.clear()
                owners.add(g)

    def fold_definitions(self):
        # Reordered or repeated members describe the same set. A switch that
        # does not change a definition must not consume the local search budget.
        for key, defs in self.defs.items():
            if len(defs) < 2:
                continue
            args = defs[0][1]
            sig = len(args) > 1, frozenset(args)
            if None in sig[1] or not all((len(v)>1, frozenset(v)) == sig for _, v in defs[1:]):
                continue
            paths = tuple(g for g, _ in defs)
            if coverage(paths, self.root) == 2:
                self.defs[key] = [(self.root, args)]
            else:
                self.uniform[key] = paths

    def set_status(self, name, query):
        """Return 0/1/2 for no, some or all paths resolving to a layer set."""
        key = _set_key(name)
        if key is None:
            return 0
        states = [bool(shape[0] and shape[1]) for shape, _ in self.variants(key, query)]
        return 2 if all(states) else int(any(states))

    def report(self, validator):
        self.fold_definitions()
        for n, region in self.uses:
            for key, site in _operands(n):
                if key is not None:
                    self.check(validator, key, region, site)
