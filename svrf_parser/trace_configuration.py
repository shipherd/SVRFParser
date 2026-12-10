"""Cross-statement rules for built-in and programmed LVS property comparisons."""

from . import ast
from .name_syntax import ascii_name_key as fold
from .preprocessor_guards import compatible, coverage, guaranteed, split_query

_PRIMITIVES = frozenset("M MP MN ME MD LDD LDDP LDDN LDDE LDDD J L D C R Q V".split())
_NONE = ((), ())
_ANY = object()


def _paths():
    return set(), set()


def _remember(paths, region, certain):
    paths[1].add(region)
    if certain:
        paths[0].add(region)


def _name(atom):
    return atom.name if isinstance(atom, ast.TraceName) else atom.value if isinstance(atom, ast.StringLiteral) else ""


def _level(region, expression):
    """Split only undecided predicates when correlations can change a conflict."""
    pending, observed = [region], set()
    while pending:
        query = pending.pop()
        witness = None

        def presence(paths):
            nonlocal witness
            if coverage(paths[0], query) == 2:
                return 2
            if not coverage(paths[1], query):
                return 0
            if witness is None:
                witness = next((p for group in paths for p in group
                                if compatible(p, query) and not guaranteed(p, query)), None)
            return 1

        value = expression(presence)
        if value == 1 and witness is not None:
            pending.extend(split_query(query, witness))
        else:
            observed.add(value)
            if value == 1 or len(observed) > 1:
                return 1
    return observed.pop()


class TraceConfiguration:
    def __init__(self):
        self.cases = {k: _paths() for k in ("LAYOUT", "SOURCE", "TYPES", "SUBTYPES")}
        self.stops = _paths()
        self.index = {}
        self.has_programs = False

    def case(self, node, words, region, certain):
        if words in {("LAYOUT", "CASE", "YES"), ("SOURCE", "CASE", "YES")}:
            _remember(self.cases[words[0]], region, certain)
        elif words[:3] == ("LVS", "COMPARE", "CASE") and "STRICT" not in words:
            flags = set(words[3:]) | {k for k in node.arguments if isinstance(k, str)}
            for k in ("TYPES", "SUBTYPES"):
                if k in flags or "YES" in flags:
                    _remember(self.cases[k], region, certain)

    def _collision(self, groups, spelling, region):
        variants = [self.index[k] for k in groups if k in self.index]
        if not variants:
            return 0

        def expression(at):
            active = 2 - at(self.stops)
            result = 0
            for group in variants:
                for other, paths in group.items():
                    match = at(paths)
                    if match and other != spelling:
                        sensitive = max((at(self.cases[k]) for k, x, y in
                                         zip(("TYPES", "SUBTYPES"), other, spelling) if x != y), default=0)
                        sensitive = min(sensitive, at(self.cases["LAYOUT"]), at(self.cases["SOURCE"]))
                        match = min(match, 2 - sensitive)
                    result = max(result, match)
                    if result == 2:
                        return active
            return min(active, result)

        return _level(region, expression)

    def _record(self, key, names, region, certain):
        variants = self.index.setdefault(key, {})
        paths = variants.get(names)
        if paths is None:
            paths = variants[names] = _paths()
        _remember(paths, region, certain)

    def check(self, v, node, lists, region, certain):
        def report(level, suffix, message, site):
            if level:
                (v.error if certain and level == 2 else v.warning)("semantic.trace_property." + suffix, message, site)

        if not node.selector:
            if node.device.upper() == "NO" and not node.args:
                _remember(self.stops, region, certain)
            return
        if self.stops[0] and coverage(self.stops[0], region) == 2:
            return
        element, model = _name(node.selector.component_type), _name(node.selector.component_subtype)
        if (not element or not node.args or not isinstance(node.args[0], ast.TraceField)
                or node.args[0].kind not in {"SOURCE", "COMPUTATION"}):
            return
        fields = {}
        for f in node.args:
            if not isinstance(f, ast.TraceField):
                continue
            if (f.kind in {"CELL LIST", "NO CELL LIST"} and ("CELL LIST" in fields or "NO CELL LIST" in fields)
                    or f.kind in {"SOURCE", "LAYOUT", "COMPUTATION", "STRING"} and f.kind in fields):
                return  # Local validation owns a malformed comparison identity.
            fields[f.kind] = f
        program = "COMPUTATION" in fields
        src = fields.get("SOURCE")
        if program == bool(src) or not program and not (src and _name(src.value) and "LAYOUT" in fields):
            return
        scope = fields.get("CELL LIST") or fields.get("NO CELL LIST")
        local = fold(_name(scope.value)) if scope else None
        if scope and not local:
            return
        if scope:
            providers = lists.get(local, _NONE)
            missing = _level(region, lambda at: 2 - max(at(self.stops), at(providers)))
            report(missing, "cell_list", "No matching LVS CELL LIST", scope.value)
        family = fold(element)
        element = family if family in _PRIMITIVES else element
        mode = "program" if program else "string" if "STRING" in fields else "numeric"
        signature = (family, mode, local, fold(model), fold(_name(src.value)) if src else "",
                     fold(_name(src.parameter)) if src else "")
        spelling = element, model
        duplicate = self._collision((signature,), spelling, region)
        report(duplicate, "duplicate_rule", "Repeated TRACE PROPERTY comparison in the same scope",
               node.selector if program else src)
        self._record(signature, spelling, region, certain)
        if self.has_programs:
            scopes = (_ANY,) if local is None else (None, local)
            mixed = self._collision(((family, not program, s) for s in scopes), (element, ""), region)
            report(mixed, "mixed_program", "Programmed and built-in comparisons for this device have overlapping scopes",
                   node.selector)
            self._record((family, program, local), (element, ""), region, certain)
            self._record((family, program, _ANY), (element, ""), region, certain)
