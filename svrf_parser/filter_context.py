"""LVS filter restrictions that depend on the primary layout format."""

from . import ast
from .command_dictionary import DRC_LAYOUT_FORMATS, layout_system_contract
from .layout_inputs import SYSTEM
from .lvs_devices import FILTER
from .preprocessor_guards import configuration_rows, coverage_excluding


def _layout_property(node):
    prop = None
    layout = source = False
    for arg in node.arguments:
        if isinstance(arg, ast.FilterProperty):
            prop = arg
        elif isinstance(arg, ast.GeometryOption):
            if arg.kind == "PROPERTY":
                prop, = arg.arguments
            elif arg.kind == "LAYOUT":
                layout = True
            elif arg.kind == "SOURCE":
                source = True
    return prop if layout or not source else None


def check(v, statements):
    geometric, other = set(), set()
    filters = []
    for node, region, certain in configuration_rows(statements, v.symbol_table.guards):
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words[:2] == SYSTEM:
            fields = node.keywords[2:] + node.arguments
            if layout_system_contract(fields) is None and fields[0] in DRC_LAYOUT_FORMATS:
                if certain:
                    geometric.add(region)
            else:
                other.add(region)
        elif certain and words == FILTER:
            prop = _layout_property(node)
            if prop is not None:
                filters.append((prop, region))

    # A later SYSTEM applies too. Do not infer a format in conflicting configurations.
    for prop, region in filters:
        level = coverage_excluding(geometric, other, region)
        if not level:
            continue
        report = v.error if level == 2 else v.warning
        if prop.parameter is not None:
            report("semantic.lvs_filter.mask_spice", "Geometric layout filters cannot use a SPICE parameter",
                   prop.parameter)
            continue  # The statement-local check already rejects string bounds with a parameter.
        for bound in prop.constraints:
            if isinstance(bound.value, ast.StringLiteral):
                report("semantic.lvs_filter.mask_string", "Geometric layout filters cannot use string bounds",
                       bound.value)
                break
