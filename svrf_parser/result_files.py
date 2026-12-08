"""Guarded DRC output identities and the contracts shared by maps of one file."""

from math import isclose
from sys import float_info

from . import ast
from .map_arrays import MapArrays
from .map_policies import EITHER_BINARY as _EITHER_BINARY, MapPolicies, effective as _effective, report as _report, verdict
from .preprocessor_guards import compatible, control_key, coverage, coverage_excluding, guaranteed
from .result_limits import UNKNOWN as _UNKNOWN
from .results_database import FORMATS, format_kind

_DYNAMIC = object()


def _target(args, start):
    for field in args[start:]:
        if isinstance(field, ast.StringLiteral):
            value = field.value
            known = value and "$" not in value and not value.upper().startswith("PIPE ")
            return field, value if known else _DYNAMIC
    return None, None  # An omitted map filename denotes the global destination.


def _format(args, default):
    fields = [f for f in args if isinstance(f, ast.GeometryOption) and f.kind in FORMATS]
    if len(fields) == 1:
        return fields[0], format_kind(fields[0].kind)
    return None, _UNKNOWN if fields else default


def _different(a, b):
    if a == b or a is _UNKNOWN or b is _UNKNOWN:
        return False
    if a is _EITHER_BINARY or b is _EITHER_BINARY:
        return a == "ASCII" or b == "ASCII"
    return True


def _disagree(a, b):
    if tuple(k for k, _ in a) != tuple(k for k, _ in b):
        return True
    return any(x is not None and y is not None and not isclose(x, y, rel_tol=8*float_info.epsilon)
               for (_, x), (_, y) in zip(a, b))


class _Output:
    __slots__ = ("globals", "formats", "selectors", "factors", "labels")

    def __init__(self):
        self.globals = set()
        self.formats = {}
        self.selectors = {}
        self.factors = {}
        self.labels = ({}, {})


def _factors(v, output, dest, options, region):
    global_level = coverage(output.globals, region)
    for family, keys in (("precision", ("PREC",)), ("magnification", ("MAG", "MAGX", "MAGY"))):
        active = [options[k] for k in keys if k in options]
        site = active[0] if active else dest
        if active:
            _report(v, global_level, site, "semantic.check_map.global_override",
                    "Per-map " + family + " cannot override the global results file")
        signature = tuple((f.kind, v.output_numbers.get(id(f.arguments[0]))) for f in active)
        variants = output.factors.setdefault(family, {})
        incompatible = set()
        for prior, owners in variants.items():
            if _disagree(prior, signature):
                incompatible.update(owners)
                if any(guaranteed(owner, region) for owner in owners):
                    break
        _report(v, coverage(incompatible, region), site, "semantic.check_map." + family + "_conflict",
                "Maps writing to one file must agree on " + family)
        variants.setdefault(signature, set()).add(region)


class ResultFiles:
    def __init__(self):
        self.files = {}
        self.configurations = set()
        self.declared = set()
        self.policies = MapPolicies()
        self.arrays = MapArrays()

    def _file(self, key):
        if key not in self.files:
            self.files[key] = _Output()
        return self.files[key]

    def declare(self, node, region):
        dest, key = _target(node.arguments, 0)
        _, fmt = _format(node.arguments, "ASCII") if dest else (None, _UNKNOWN)
        opts = {f.kind: f for f in node.arguments if isinstance(f, ast.GeometryOption)}
        self.configurations.add((key if dest else _DYNAMIC, fmt, region, self.policies.labels(opts) if dest else (_UNKNOWN, _UNKNOWN)))
        self.declared.add(region)
        if dest and key is not _DYNAMIC:
            self._file(key).globals.add(region)

    def worlds(self, query):
        for key, fmt, owner, labels in self.configurations:
            if compatible(owner, query):
                yield key, fmt, owner, labels
        if coverage(self.declared, query) < 2:
            yield _DYNAMIC, None, None, (None, None)

    def level(self, owners, query, world):
        if world is not None or not self.declared:
            return coverage(owners, query, within=world)
        # On paths with no global declaration, implied maps still share one
        # logical file. Prove coverage only outside the declared alternatives.
        possible = coverage_excluding(owners, self.declared, query)
        return 2 if possible and coverage(owners | self.declared, query) == 2 else possible

    def sources(self, key, output, target):
        implicit = key is None
        shares = implicit or (key is not _DYNAMIC and key == target)
        sources = [output] if output is not None else []
        if shares and target is not _DYNAMIC:
            other = self.files.get(target if implicit else None)
            if other is not None:
                sources.append(other)
        return shares, sources

    def check(self, v, node, region):
        args = node.arguments
        dest, key = _target(args, 1)
        output = self._file(key) if key is not _DYNAMIC else None
        options = {f.kind: f for f in args if isinstance(f, ast.GeometryOption)}
        fmt_site, fmt = _format(args, None)
        name = args[0].value
        selector = control_key(name) if name and not any(c in name for c in "$*?") and not name.startswith(("/", "!/")) else None
        # A world is a declared destination and format, not a Cartesian
        # product of independent file and format predicates.
        levels = [[], []]
        modes = set()
        for target, default, owner, _ in self.worlds(region):
            global_file, sources = self.sources(key, output, target)
            effective = _effective(fmt, default)
            modes.add(effective)
            mismatches, duplicates = set(), set()
            for source in sources:
                for prior, paths in source.formats.items():
                    if _different(effective, _effective(prior, default)):
                        mismatches.update(paths)
                if selector is not None:
                    duplicates.update(source.selectors.get(selector, ()))
            global_conflict = owner is not None and global_file and _different(effective, default)
            levels[0].append(2 if global_conflict else self.level(mismatches, region, owner))
            levels[1].append(self.level(duplicates, region, owner))
        _report(v, verdict(levels[0]), fmt_site or dest or args[0], "semantic.check_map.format_conflict",
                "A results file cannot have different output formats")
        _report(v, verdict(levels[1]), args[0], "semantic.check_map.duplicate_mapping",
                "A rule or group cannot be mapped to the same results file twice")
        if fmt is None:
            def mode_level(mode):
                return 2 if modes == {mode} else int(mode in modes)
            for field in args[1:]:
                if isinstance(field, ast.GeometryOption) and field.kind in {"AUTOREF", "PSEUDO SNAPREDUCE"}:
                    _report(v, mode_level("OASIS" if field.kind == "AUTOREF" else "GDS"), field,
                            "semantic.check_map.option_format", "This map option is incompatible with the output format")
                elif not isinstance(field, (ast.GeometryOption, ast.StringLiteral)) and (x := v.output_numbers.get(id(field))) is not None and 65535 < x <= 4294967295 and x.is_integer():
                    _report(v, mode_level("GDS"), field, "semantic.directive.invalid_value", "Invalid output layer or datatype")
        self.policies.check(self, v, node, region, selector, output, key, options, fmt)
        if "AREF" in options or "AUTOREF" in options:
            self.arrays.check(self, v, args, region, key, output)
        if output is not None:
            output.formats.setdefault(fmt, set()).add(region)
            if selector is not None:
                output.selectors.setdefault(selector, set()).add(region)
            if dest:
                _factors(v, output, dest, options, region)
