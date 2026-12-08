"""Deck precision after preprocessing, independent of layout-grid RESOLUTION."""

from math import isfinite, ulp

from . import ast
from .preprocessor_guards import compatible, configuration_rows, coverage


def _scale(args):
    if len(args) not in (1, 2) or any(type(x) not in (int, float) or x <= 0 for x in args):
        return None
    try:
        if len(args) == 2 and not all(float(x).is_integer() for x in args):
            return None
        result = float(args[0]) if len(args) == 1 else args[1] / args[0]
    except OverflowError:
        return None
    return result if isfinite(result) and result > 0 else None


class DatabaseUnits:
    """Use a scale only if every reachable configuration at the field agrees."""

    def __init__(self, statements, guards):
        self._possible, self._certain = {}, {}
        self._unknown = set()
        root = guards.root
        for n, r, certain in configuration_rows(statements, guards):
            if isinstance(n, (ast.Include, ast.EncryptedBlock, ast.TvfScript)):
                self._unknown.add(r)
            elif isinstance(n, ast.Directive) and n.keywords == ["PRECISION"]:
                x = _scale(n.arguments)
                if x is None:
                    self._unknown.add(r)
                else:
                    self._possible.setdefault(x, set()).add(r)
                    if certain:
                        self._certain.setdefault(x, set()).add(r)
        self._uniform = self._resolve(root)
        self._cache = {root: self._uniform}

    def _resolve(self, query):
        if any(compatible(r, query) for r in self._unknown):
            return None
        scales = [x for x, rows in self._possible.items() if any(compatible(r, query) for r in rows)]
        if not scales:
            return 1000.0
        if len(scales) == 1 and (scales[0] == 1000 or coverage(self._certain.get(scales[0], ()), query) == 2):
            return scales[0]
        return None

    def at(self, region):
        if region is None:
            return None
        if self._uniform is not None:
            return self._uniform
        if region not in self._cache:
            self._cache[region] = self._resolve(region)
        return self._cache[region]


def off_database_grid(value, scale):
    if scale is None or not isfinite(dbu := value * scale):
        return False
    if dbu == 0:
        return value != 0
    near = round(dbu)
    return dbu != near and (not near or abs(dbu-near) > min(1e-8, 2*ulp(dbu)))
