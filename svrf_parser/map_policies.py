"""Compare per-rule counts and per-file labels without evaluating the environment."""

from typing import NamedTuple

from . import ast, result_limits
from .preprocessor_guards import compatible, control_key, coverage, guaranteed, split_query

CAPS = ("MAXIMUM RESULTS", "MAXIMUM VERTICES")
LABELS = ("PREFIX", "APPEND")
_UNKNOWN, _ALL = result_limits.UNKNOWN, result_limits.ALL
EITHER_BINARY = object()
_NOT_STRING = object()


def effective(fmt, global_fmt):
    if fmt is not None:
        return fmt
    if global_fmt is _UNKNOWN:
        return EITHER_BINARY
    return "OASIS" if global_fmt == "OASIS" else "GDS"


def verdict(values):
    return 2 if values and min(values) == 2 else int(any(values))


def report(v, level, site, code, message):
    if level:
        (v.error if level == 2 else v.warning)(code, message, site)


class _Choice(NamedTuple):
    rows: tuple
    default: object


def _value(spec, query, pivots):
    if not isinstance(spec, _Choice):
        return spec
    live = [(r, x) for r, x in spec.rows if compatible(r, query)]
    choices = {x for _, x in live}
    if coverage({r for r, _ in live}, query) != 2:
        choices.add(spec.default)
    if len(choices) == 1:
        return choices.pop()
    if not pivots:
        pivots.extend(r for r, _ in live if not guaranteed(r, query))
    return _UNKNOWN


def _proof(query, evaluate):
    # Split only on an undecided declaration that can change this comparison.
    # If the proof budget runs out, retain only already witnessed conflicts.
    budget = 128
    def visit(q):
        nonlocal budget
        pivots = []
        level = evaluate(q, pivots)
        if level == 2 or not pivots or not budget:
            return level
        budget -= 1
        left, right = split_query(q, pivots[0])
        a, b = visit(left), visit(right)
        return 2 if a == b == 2 else int(bool(a or b or level))
    return visit(query)


def _count_diff(a, b, axis, a_fmt, b_fmt):
    if a == b or _UNKNOWN in (a, b):
        return False
    if _ALL in (a, b):
        mode = a_fmt if a is _ALL else b_fmt
        n = b if a is _ALL else a
        if axis == 0:
            return n != 2**64
        if mode == "GDS":
            return min(n, 8190) != 8190
        if mode == "OASIS":
            return min(n, 2**32) != 2**32
        # The manual gives no separate numeric expansion of ALL for ASCII.
        return False
    return True


class MapPolicies:
    def __init__(self):
        self.active = set()
        self.variables = {}
        self.use_order = {}
        self.defaults = [[], []]
        self.rules = {}

    def watch(self, node, mapping, order):
        for f in node.arguments:
            if isinstance(f, ast.GeometryOption):
                name = f.kind.removesuffix(" ALL")
                if mapping and name in (*CAPS, *LABELS, "AREF", "AUTOREF"):
                    self.active.add(name)
                if name in (*LABELS, "AREF", "AUTOREF") and f.arguments:
                    self.variables.setdefault(control_key(f.arguments[0].value), [])
                    self.use_order[id(f.arguments[0])] = order

    def variable(self, node, region, order):
        entries = self.variables.get(control_key(node.name))
        if entries is not None:
            values = node.values
            value = _UNKNOWN
            if not node.environment:
                if len(values) != 1 or isinstance(values[0], ast.NumberLiteral):
                    value = _NOT_STRING
                elif isinstance(values[0], ast.StringLiteral):
                    value = values[0].value
            entries.append((order, region, value))

    def string(self, f):
        use = self.use_order[id(f)]
        rows = tuple((r, x) for order, r, x in self.variables[control_key(f.value)] if order < use)
        fallback = _UNKNOWN if "$" in f.value else f.value
        return _Choice(rows, fallback) if rows else fallback

    def labels(self, opts):
        return tuple(self.string(opts[k].arguments[0]) if k in opts else None for k in LABELS)

    def maximum(self, v, node, region):
        axis = int(tuple(node.keywords) == result_limits.VERTEX)
        spec = result_limits.count_value(v, result_limits.value_field(node), 4 if axis else 0)
        self.defaults[axis].append((region, spec))

    def check(self, files, v, node, region, selector, output, key, opts, fmt):
        if not self.active:
            return
        rules = self.rules.setdefault(selector, ({}, {})) if selector is not None and self.active.intersection(CAPS) else None
        for axis, option in enumerate(CAPS):
            if rules is None or option not in self.active:
                continue
            field = opts.get(option) or opts.get(option + " ALL")
            raw = (None if field is None else _ALL if not field.arguments else
                   result_limits.count_value(v, field.arguments[0], 4 if axis else 0))
            hist = rules[axis]
            def counts(q, pivots):
                levels = []
                for _, default, owner, _ in files.worlds(q):
                    inherited = _value(_Choice(tuple(self.defaults[axis]), 4096 if axis else 1000), q, pivots) if (
                        self.defaults[axis] and (raw is None or any(old is None for old, _ in hist))) else (4096 if axis else 1000)
                    a = inherited if raw is None else raw
                    wrong = set()
                    for (old, prior_fmt), paths in hist.items():
                        if raw == old:
                            continue
                        b = inherited if old is None else old
                        if _count_diff(a, b, axis, effective(fmt, default), effective(prior_fmt, default)):
                            wrong.update(paths)
                    levels.append(files.level(wrong, q, owner))
                return verdict(levels)
            if hist and any(old != raw for old, _ in hist):
                level = _proof(region, counts)
                report(v, level, field or node.arguments[0], "semantic.check_map." + ("maximum_vertices" if axis else "maximum_results"),
                             "Maps for one rule or group must agree on its maximum count")
            hist.setdefault((raw, fmt if axis and raw in (None, _ALL) else None), set()).add(region)
        if not self.active.intersection(LABELS):
            return
        labels = self.labels(opts)
        for axis, option in enumerate(LABELS):
            if option not in self.active:
                continue
            raw = labels[axis]
            if isinstance(raw, _Choice):
                invalid = _proof(region, lambda q, pivots: 2 if _value(raw, q, pivots) is _NOT_STRING else 0)
                report(v, invalid, opts[option].arguments[0], "semantic.check_map.label_value",
                       "A map label requires a single string value")
            if output is None:
                continue
            def compare(q, pivots):
                levels = []
                for target, _, owner, global_labels in files.worlds(q):
                    shares, sources = files.sources(key, output, target)
                    inherited = global_labels[axis] if owner is not None else _UNKNOWN if key is None else None
                    a = _value(inherited if raw is None else raw, q, pivots)
                    def different(b):
                        b = _value(b, q, pivots)
                        return a not in (_UNKNOWN, _NOT_STRING) and b not in (_UNKNOWN, _NOT_STRING) and (a or "") != (b or "")
                    if shares and owner is not None and raw is not None and different(inherited):
                        levels.append(2)
                        continue
                    wrong = set()
                    for source in sources:
                        for old, paths in source.labels[axis].items():
                            if old != raw and different(inherited if old is None else old):
                                wrong.update(paths)
                    levels.append(files.level(wrong, q, owner))
                return verdict(levels)
            level = _proof(region, compare)
            report(v, level, opts.get(option) or node.arguments[0], "semantic.check_map." + option.lower() + "_conflict",
                         "Maps writing to one file must agree on " + option)
            output.labels[axis].setdefault(raw, set()).add(region)
