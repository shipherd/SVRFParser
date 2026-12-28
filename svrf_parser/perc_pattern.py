"""Global PERC pattern files and per-load overrides."""

from . import ast
from .preprocessor_guards import compatible, configuration_rows, coverage, coverage_excluding, guarded_fields
from .semantic_directive_contracts import LVS_COMPARE_CASE_CONTRACT


PATH = ("PERC", "PATTERN", "PATH")
_COMPARE = ("LVS", "COMPARE", "CASE")
_LAYOUT = ("LAYOUT", "CASE", "YES")
_SOURCE = ("SOURCE", "CASE", "YES")
_FIELDS = LVS_COMPARE_CASE_CONTRACT.ordered_values["fields"]


def _sensitive(args):
    # TYPES selects templates; NAMES selects device and net names. Ignore malformed selectors.
    return args == ["YES"] or (
        args and args[0] in ("NAMES", "TYPES") and args == [field for field in _FIELDS if field in args]
    )


def _check_load(v, load, region):
    patterns, selected, names = {}, set(), set()
    for item, owner in guarded_fields(load.body, v.symbol_table.guards, region):
        # Selector names can spell keywords. Only clause nodes introduce fields.
        words = item.keywords if isinstance(item, ast.Directive) else ()
        if words == ["SELECT"]:
            selected.add(owner)
        elif words == ["PATTERN"]:
            if level := coverage(selected, owner):
                (v.error if level == 2 else v.warning)(
                    "semantic.directive.argument_shape", "PATTERN must precede SELECT", item)
            elif level := coverage(patterns, owner):
                (v.error if level == 2 else v.warning)(
                    "semantic.directive.duplicate", "Only one PATTERN is allowed per PERC LOAD", item)
            elif not item.arguments:
                v.error("semantic.directive.missing_argument", "Expected a pattern filename", item)
            elif not item.arguments[0].value:
                v.error("semantic.directive.invalid_value", "Expected a nonempty pattern filename", item.arguments[0])
            else:
                patterns[owner] = item
        elif patterns and (level := coverage_excluding(patterns, selected, owner)):
            (v.error if level == 2 else v.warning)(
                "semantic.directive.argument_shape", "Expected SELECT after the pattern filename", item)
            return
        elif patterns and words and words[0] == "SELECTTYPE":
            if level := coverage_excluding(patterns, names, owner):
                (v.error if level == 2 else v.warning)(
                    "semantic.directive.missing_argument", "Expected a procedure before SELECTTYPE", item)
                return
        elif patterns and (isinstance(item, ast.PercGroup) or isinstance(item, ast.StringLiteral) and item.value):
            names.add(owner)
    for owner, item in patterns.items():
        if (level := coverage(names, owner)) != 2:
            (v.warning if level else v.error)(
                "semantic.directive.missing_argument", "Expected SELECT with a procedure after PATTERN", item)


def finish(v, statements):
    possible = {key: set() for key in (_COMPARE, _LAYOUT, _SOURCE)}
    enabled = {key: set() for key in possible}
    paths = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if isinstance(node, ast.PercLoad):
            _check_load(v, node, region)
            continue
        if not isinstance(node, ast.Directive):
            continue
        words, args = tuple(node.keywords), node.arguments
        if words == PATH:
            if len(args) == 1 and isinstance(args[0], str) and args[0]:
                paths.append((node, region, certain))
        elif (words == _COMPARE and _sensitive(args)) or (words in (_LAYOUT, _SOURCE) and not args):
            possible[words].add(region)
            if certain:
                enabled[words].add(region)

    seen = set()
    for node, region, certain in paths:
        # A per-load PATTERN is an override, not a second global declaration.
        if certain:
            if level := coverage(seen, region):
                (v.error if level == 2 else v.warning)(
                    "semantic.directive.duplicate", "PERC PATTERN PATH may be specified only once", node)
            seen.add(region)
        if not any(coverage_excluding(possible[_COMPARE], enabled[side], region)
                   for side in (_LAYOUT, _SOURCE)):
            continue
        # Both inputs must be possible together, not just in opposite arms.
        definite = certain and coverage(enabled[_COMPARE], region) == 2 and not any(
            compatible(layout, region) and coverage(possible[_SOURCE], region, within=layout)
            for layout in possible[_LAYOUT])
        (v.error if definite else v.warning)(
            "semantic.perc.pattern_case_required",
            "Case-sensitive PERC pattern matching requires LAYOUT CASE YES and SOURCE CASE YES", node)
