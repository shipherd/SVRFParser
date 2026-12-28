"""Original layer identity and guarded connectivity participation."""

from .name_syntax import ascii_name_key, connect_layer_key, in_layer_range, layer_name_key, original_layer_key
from .preprocessor_guards import compatible, coverage, guaranteed, split_query
from .semantic_copy_identity import CopyIdentities


class ConnectivityLayers:
    def __init__(self, root):
        self.root = root
        self.orders, self.aliases = [], []
        self.attachments = []
        self.literal_names = {}
        self.parent, self.size = {}, {}
        self.edges = {}
        self.participants = ({}, {})
        self.unknown = (set(), set())
        self.cache = ({}, {})
        self.open_upper = {}
        self.copies = CopyIdentities(root)

    def find(self, key):
        p = self.parent
        while key in p:
            other = p[key]
            p[key] = p.get(other, other)
            key = other
        return key

    def alias(self, node, region):
        a = layer_name_key(node.name)
        # In an explicit LAYER name, quoted * and ? are literal symbols.
        if a is None and isinstance(node.name, str) and node.name and "$" not in node.name:
            a = False, ascii_name_key(node.name)
            self.literal_names[a[1]] = a
        if len(node.numbers) != 1:
            return  # A whole set is not interchangeable with any one of its members.
        b = original_layer_key(node.numbers[0])
        if a is None or b is None:
            return
        self.copies.define(a, b, 0, region)
        self.relate(a, b, region)

    def relate(self, a, b, region):
        if region is not self.root:
            self.aliases.append((a, b, region))
            return
        a, b = self.find(a), self.find(b)
        if a != b:
            if self.size.get(a, 1) < self.size.get(b, 1):
                a, b = b, a
            self.parent[b] = a
            self.size[a] = self.size.get(a, 1) + self.size.pop(b, 1)

    def prepare(self, opaque):
        self.copies.project(self.relate)
        for paths in self.unknown:
            paths.update(opaque)
        for i, (a, b, region) in enumerate(self.aliases):
            a, b = self.find(a), self.find(b)
            if a != b:
                self.edges.setdefault(a, []).append((b, region, i))
                self.edges.setdefault(b, []).append((a, region, i))

    def inputs(self, node, owner):
        keys = []
        for i, value in enumerate((*node.layers, node.via_layer)):
            key = None
            if value is not None:
                site = node.layer_site(i) if i < len(node.layers) else node.via_site()
                key = connect_layer_key(value, site)
                if key is None and self.literal_names:
                    key = self.literal_names.get(ascii_name_key(value))
                key = self.find(key)
                upper_donor = not node.soft or 0 < i < len(node.layers)
                for upper in (False, True):
                    if not (upper_donor if upper else self.orders or self.attachments):
                        continue
                    if key is None:
                        self.unknown[upper].add(owner)
                    else:
                        self.participants[upper].setdefault(key, set()).add(owner)
            keys.append(key)
        return keys

    def status(self, key, region, *, upper=False):
        cache, participants, unknown = self.cache[upper], self.participants[upper], self.unknown[upper]
        if (key, region) in cache:
            return cache[key, region]
        if upper and unknown and region not in self.open_upper:
            self.open_upper[region] = any(compatible(g, region) for g in unknown)
        if self.root in participants.get(key, ()) or (upper and self.open_upper.get(region)):
            cache[key, region] = 2
            return 2
        if key not in self.edges and not unknown:
            cache[key, region] = coverage(participants.get(key, ()), region)
            return cache[key, region]

        def scan(start, query, only_certain):
            owners, seen, pending = set(unknown), {start}, [start]
            boundary = None
            while pending:
                k = pending.pop()
                owners.update(participants.get(k, ()))
                for other, guard, index in self.edges.get(k, ()):
                    if other in seen or not compatible(guard, query):
                        continue
                    if only_certain and not guaranteed(guard, query):
                        if boundary is None or index < boundary[0]:
                            boundary = index, guard
                        continue
                    seen.add(other)
                    pending.append(other)
            return coverage(owners, query), boundary

        def participation(key, query, budget, depth=0):
            low, boundary = scan(key, query, True)
            if low == 2 or boundary is None:
                return low
            high, _ = scan(key, query, False)
            if high == low:
                return low
            # Only split uncertain aliases, not every switch in the deck.
            if not budget[0] or depth == 32:
                return 1
            budget[0] -= 1
            lo, hi = split_query(query, boundary[1])
            left = participation(key, lo, budget, depth+1)
            if left == 1:
                return 1
            return left if participation(key, hi, budget, depth+1) == left else 1

        cache[key, region] = participation(key, region, [128])
        return cache[key, region]

    @staticmethod
    def valid_number(validator, key, site):
        if key is not None and key[0] and not in_layer_range(key[1]):
            validator.error("semantic.connect.layer_number_range", "Original layer number must be between 0 and 1048575", site)
            return False
        return True

    def report_attachments(self, validator, closed):
        for n, region in self.attachments:
            for i, value in enumerate((n.layer, n.net)):
                site = n.layer_site(i)
                key = connect_layer_key(value, site)
                if not self.valid_number(validator, key, site) or key is None or not (i and closed):
                    continue
                status = self.status(self.find(key), region)
                if not status:
                    validator.error("semantic.attach.target_not_connected", "ATTACH target is not an input to CONNECT or SCONNECT", site)
                elif status == 1:
                    validator.warning("semantic.attach.target_conditional", "ATTACH target is not connected on every known branch", site)

    def report_orders(self, validator, closed):
        prior = set()
        for node, region in self.orders:
            status = coverage(prior, region)
            if status == 2:
                validator.error("semantic.connect.duplicate_label_order", "Only one LABEL ORDER is allowed in an extraction mode", node)
            elif status == 1:
                validator.warning("semantic.connect.conditional_label_order", "An earlier LABEL ORDER may apply in the same extraction mode", node)
            prior.add(region)
            for i, value in enumerate(node.arguments):
                key = original_layer_key(value)
                if key is None:
                    continue
                site = node.argument_site(i)
                if not self.valid_number(validator, key, site) or not closed:
                    continue
                key = self.find(key)
                status = self.status(key, region)
                if not status:
                    validator.error("semantic.connect.label_not_connected", "LABEL ORDER layer is not an input to CONNECT or SCONNECT", site)
                elif status == 1:
                    validator.warning("semantic.connect.label_conditional", "LABEL ORDER layer is not connected on every known branch", site)
