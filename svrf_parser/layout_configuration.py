"""Relationships between database input settings in reachable deck configurations."""

from . import ast
from .layout_inputs import (BUMP2, MAGNIFY, MULTIPLE_HEAD, PATH, PATH2, PATH_MULTIPLES, PATHS,
                            PLACEMENT, PRIMARY2, SOURCE_PATH, SOURCE_PRIMARY, SOURCE_SYSTEM, SYSTEM, SYSTEM2)
from .preprocessor_guards import compatible, coverage, guaranteed

_SECONDARY = (PATH2, PRIMARY2, SYSTEM2)
_PROJECT = "semantic.layout_input."
_SOURCE = "semantic.source_input."


class _Regions:
    def __init__(self):
        self.possible = set()
        self.certain = set()

    def add(self, region, certain):
        self.possible.add(region)
        if certain:
            self.certain.add(region)

    def missing(self, region, certain):
        if coverage(self.certain, region) == 2:
            return 0
        return 2 if certain and not coverage(self.possible, region) else 1

    def conflict(self, v, site, region, certain, suffix, message):
        if coverage(self.possible, region):
            report = v.error if certain and coverage(self.certain, region) == 2 else v.warning
            report(_PROJECT + suffix, message, site)


class _Database:
    def __init__(self):
        self.lefdef = _Regions()
        self.paths = []

    def record(self, node, region, certain):
        args = node.arguments
        if any(isinstance(a, ast.LayoutInputFile) for a in args):
            self.paths.append((node, region, certain))
        elif args and isinstance(args[0], ast.Include):
            self.paths.append((node, region, False))

    def check_file_count(self, v, node, region, certain):
        args = node.arguments
        if (not self.lefdef.possible or len(args) != 1 or not isinstance(args[0], ast.LayoutInputFile)
                or not coverage(self.lefdef.possible, region)):
            return
        # A second filename may be on another statement, or split across branches.
        others = _Regions()
        for other, arm, known in self.paths:
            if other is node or not compatible(arm, region):
                continue
            if known and guaranteed(arm, region):
                return
            others.add(arm, known)
        if all(coverage(others.certain, region, within=fmt) == 2
               for fmt in self.lefdef.possible if compatible(fmt, region)):
            return
        definite = certain and coverage(self.lefdef.certain, region) == 2 and not others.possible
        (v.error if definite else v.warning)(_PROJECT + "lefdef_paths",
            "LEFDEF requires at least two input filenames for this database", args[0].path)


def _source_format(node):
    fields = node.keywords[2:] + node.arguments
    if len(fields) == 1 and type(fields[0]) is str and fields[0] in {"CNET", "SPICE"}:
        return fields[0]
    return None


class _SourceDatabase:
    def __init__(self):
        self.paths = _Regions()
        self.cnet = _Regions()
        self.prior_files = _Regions()

    def check_files(self, v, node, region, certain):
        if not self.cnet.possible:
            return
        for i, name in enumerate(node.arguments):
            if not isinstance(name, str) or not name:
                continue
            # Both CNET and a prior filename must be possible in the *same* configuration.
            if any(compatible(fmt, region) and coverage(self.prior_files.possible, region, within=fmt)
                   for fmt in self.cnet.possible):
                definite = (certain and coverage(self.cnet.certain, region) == 2
                            and coverage(self.prior_files.certain, region) == 2)
                (v.error if definite else v.warning)(_SOURCE + "cnet_paths",
                    "CNET accepts only one source database directory", node.argument_site(i))
            self.prior_files.add(region, certain)


class LayoutConfiguration:
    def __init__(self):
        self.db = {PATH: _Database(), PATH2: _Database()}
        self.source = _SourceDatabase()
        self.place = _Regions()
        self.placement = _Regions()
        self.secondary = {k: _Regions() for k in _SECONDARY}
        self.multiples = {k: _Regions() for k in MULTIPLE_HEAD}
        self.seen = {}
        self.reported = {}

    def collect(self, node, words, region, certain):
        if words == SOURCE_PATH:
            self.source.paths.add(region, certain)
        elif words == SOURCE_SYSTEM and _source_format(node) == "CNET":
            self.source.cnet.add(region, certain)
        if words in self.secondary:
            self.secondary[words].add(region, certain)
        if words in PATHS:
            self.db[words].record(node, region, certain)
        elif words in PATH_MULTIPLES:
            self.multiples[PATH_MULTIPLES[words]].add(region, certain)
        elif words == PLACEMENT:
            self.placement.add(region, certain)
        elif words == MAGNIFY and any(isinstance(f, ast.GeometryOption) and f.kind == "PLACE" for f in node.arguments):
            self.place.add(region, certain)
        elif words in (SYSTEM, SYSTEM2):
            values = node.keywords[2:] + node.arguments
            if len(values) == 1 and type(values[0]) is str and values[0] == "LEFDEF":
                self.db[PATH if words == SYSTEM else PATH2].lefdef.add(region, certain)

    def require_multiple(self, v, name, region, certain):
        head = MULTIPLE_HEAD.get(name.name)
        if head is not None and (level := self.multiples[name.name].missing(region, certain)):
            (v.error if level == 2 else v.warning)("semantic.layout_exception.missing_multiple",
                f"{name.name} requires {' '.join(head)}", name)

    def check(self, v, node, words, region, certain):
        if words == SOURCE_PATH:
            self.source.check_files(v, node, region, certain)
            return
        if words == SOURCE_SYSTEM:
            if not _source_format(node):
                return
            if level := self.source.paths.missing(region, certain):
                reported = self.reported.setdefault((SOURCE_PATH, level), set())
                if coverage(reported, region) != 2:
                    (v.error if level == 2 else v.warning)(_SOURCE + "missing_path",
                        "SOURCE SYSTEM requires SOURCE PATH", node)
                    reported.add(region)
        if words in self.secondary or words == BUMP2:
            for k, owners in self.secondary.items():
                if k != words and (level := owners.missing(region, certain)):
                    reported = self.reported.setdefault((k, level), set())
                    if coverage(reported, region) != 2:
                        (v.error if level == 2 else v.warning)(_PROJECT + "missing_" + k[1].lower(),
                            "Second layout requires " + " ".join(k), node)
                        reported.add(region)
        if words not in PATHS:
            if certain and words != PRIMARY2:
                owners = self.seen.setdefault(words, set())
                level = coverage(owners, region)
                if level:
                    code = (_SOURCE if words in (SOURCE_PRIMARY, SOURCE_SYSTEM) else _PROJECT) + "duplicate"
                    (v.error if level == 2 else v.warning)(code, "This input setting can be specified only once", node)
                owners.add(region)
            if words == MAGNIFY:
                self.placement.conflict(v, node, region, certain, "placement_magnification",
                    "LAYOUT MAGNIFY cannot be used with LAYOUT PLACEMENT MULTIPLE")
            return
        db = self.db[words]
        db.check_file_count(v, node, region, certain)
        for item in node.arguments:
            if not isinstance(item, ast.LayoutInputFile):
                continue
            for f in item.options:
                if f.kind not in {"MAG", "MAG AUTO", "MAGX", "MAGY"}:
                    continue
                db.lefdef.conflict(v, f, region, certain, "lefdef", "LEFDEF does not support per-file magnification")
                if f.kind in {"MAG", "MAG AUTO"}:
                    self.place.conflict(v, f, region, certain, "place", "Per-file MAG is incompatible with LAYOUT MAGNIFY PLACE")
                    self.placement.conflict(v, f, region, certain, "placement_magnification",
                        "Per-file MAG cannot be used with LAYOUT PLACEMENT MULTIPLE")
