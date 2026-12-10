"""Whole-deck relationships between independently parsed input and output controls."""

from . import ast, layout_exceptions, layout_inputs, pin_reports, report_warnings, result_limits, result_magnification, result_reporting, results_database
from .layout_configuration import LayoutConfiguration
from .preprocessor_guards import configuration_rows, coverage, guarded_fields
from .result_files import ResultFiles
from . import virtual_connect
from .trace_configuration import TraceConfiguration
from .configuration_macros import Projection
from . import trace_property

_TRACKED = {layout_exceptions.SEVERITY, report_warnings.HEAD, *result_magnification.HEADS, *results_database.HEADS,
            results_database.PRECISION, result_reporting.EXECUTE_ERC, *result_reporting.CELL_NAMES, *result_limits.GLOBAL_HEADS}


def finish(v, statements):
    rows = []
    databases, possible_databases = set(), set()
    svdb, possible_svdb = set(), set()
    has_maps = False
    layout = LayoutConfiguration()
    virtual = virtual_connect.Configuration()
    trace = TraceConfiguration()
    macros = Projection(statements) if v.symbol_table.macro_definitions else None
    projected = macros is not None and macros.active
    for order, (node, region, certain) in enumerate(configuration_rows(statements, v.symbol_table.guards)):
        if isinstance(node, ast.TraceProperty):
            if projected:
                continue
            if node.args and isinstance(node.args[0], ast.TraceField) and node.args[0].kind == "COMPUTATION":
                trace.has_programs = True
            rows.append((node, region, certain, None, order))
            continue
        if not isinstance(node, ast.Directive):
            continue
        words = tuple(node.keywords)
        if words[:2] in {("LAYOUT", "CASE"), ("SOURCE", "CASE"), ("LVS", "COMPARE")}:
            trace.case(node, words, region, certain)
        if words[:1] == ("VIRTUAL",) or words == virtual_connect.LIST:
            if projected:
                continue
            key = virtual.collect(node, words, region, certain)
            if key:
                rows.append((node, region, certain, key, order))
            continue
        if words[:2] in layout_inputs.CONFIG_SYSTEMS:
            words = words[:2]
        if words in layout_inputs.HEADS or words in layout_inputs.CONFIG_SYSTEMS:
            layout.collect(node, words, region, certain)
            rows.append((node, region, certain, words, order))
        elif words == layout_exceptions.DATABASE:
            possible_databases.add(region)
            if certain:
                databases.add(region)
        elif words == pin_reports.SVDB:
            args = node.arguments
            if args and args[0].value:
                for f, arm in guarded_fields(args[1:], v.symbol_table.guards, region):
                    if f.kind in pin_reports.MODES:
                        possible_svdb.add(arm)
                        if certain:
                            svdb.add(arm)
        elif words == pin_reports.PINS:
            if node.arguments and isinstance(node.arguments[0], ast.GeometryOption):
                rows.append((node, region, certain, words, order))
        elif words in _TRACKED:
            rows.append((node, region, certain, words, order))
            has_maps |= certain and words == result_magnification.MAP
    if has_maps:
        files = ResultFiles()
        for node, region, certain, words, order in rows:
            if certain and words in (result_magnification.MAP, results_database.OUTPUT):
                files.policies.watch(node, words == result_magnification.MAP, order)
        if files.policies.active and files.policies.variables:
            for order, (node, region, certain) in enumerate(configuration_rows(statements, v.symbol_table.guards)):
                if certain and isinstance(node, ast.VariableDef):
                    files.policies.variable(node, region, order)
        for node, region, certain, words, _ in rows:
            if certain and words == results_database.OUTPUT:
                files.declare(node, region)
            elif certain and words in result_limits.DRC_HEADS:
                files.policies.maximum(v, node, region)
    seen, directions, arrays = {}, set(), set()
    for node, region, certain, words, _ in rows:
        if words is None:
            trace.check(v, node, virtual.lists, region, certain)
            continue
        args = node.arguments
        if words in (virtual_connect.NAME, virtual_connect.DEPTH, virtual_connect.BOX_COLON, virtual_connect.LIST):
            virtual.check(v, node, words, region, certain)
            continue
        if words in layout_inputs.HEADS or words in layout_inputs.CONFIG_SYSTEMS:
            layout.check(v, node, words, region, certain)
            continue
        if words == pin_reports.PINS:
            if coverage(svdb, region) < 2:
                report = v.warning if not certain or coverage(possible_svdb, region) else v.error
                report("semantic.pinswapped.missing_svdb", "ORIGINAL SUBTYPE requires MASK SVDB DIRECTORY with CCI, QUERY or XDB", args[0])
            continue
        if words == layout_exceptions.SEVERITY:
            layout.require_multiple(v, args[0], region, certain)
            if len(args) > 2 and coverage(databases, region) < 2:
                report = v.warning if not certain or coverage(possible_databases, region) else v.error
                report("semantic.layout_exception.missing_rdb", "An RDB output needs an active global exception database", args[2])
        if not certain:
            continue
        if words == report_warnings.HEAD:
            toggle = report_warnings.toggle(args)
            owners = [seen.setdefault((words,k), set()) for k in ((toggle,) if toggle else report_warnings.SCOPES)]
            level = coverage(set().union(*owners), region)
            if level:
                (v.error if level == 2 else v.warning)("semantic.results.duplicate", "Overlapping LVS warning report settings", node)
            for prior in owners:
                prior.add(region)
            continue
        if words != result_magnification.MAP:
            severity = words == layout_exceptions.SEVERITY
            name = (words, args[0].name) if severity else words
            prior = seen.setdefault(name, set())
            level = coverage(prior, region)
            if level:
                report = v.error if level == 2 else v.warning
                report("semantic.layout_exception.duplicate" if severity else "semantic.results.duplicate",
                       "This configuration can be specified only once", node)
            prior.add(region)
        else:
            files.check(v, node, region)
        if words == result_magnification.GLOBAL and result_magnification.directional(args):
            own, other = directions, arrays
        elif words == result_magnification.MAP:
            keys = {f.kind for f in args if isinstance(f, ast.GeometryOption)}
            if not keys.intersection({"AREF", "AUTOREF"}) or keys.intersection({"MAG", "MAGX", "MAGY"}):
                continue
            own, other = arrays, directions
        else:
            continue
        level = coverage(other, region)
        if level:
            report = v.error if level == 2 else v.warning
            report("semantic.results.array_magnification", "An array output cannot inherit directional magnification", node)
        own.add(region)
    if projected:
        _connections(v, macros)


def _connections(v, macros):
    virtual, trace, rows = virtual_connect.Configuration(), TraceConfiguration(), []
    for node, region, certain, instance in macros.events(v):
        if isinstance(node, ast.TraceProperty):
            if instance:
                trace_property.validate(v,node)
            if node.args and node.args[0].kind == "COMPUTATION":
                trace.has_programs = True
            rows.append((node,region,certain,None))
        else:
            words = tuple(node.keywords)
            if words[:2] == ("VIRTUAL","CONNECT") or words == virtual_connect.LIST:
                if instance and words in virtual_connect.HEADS:
                    virtual_connect.validate(v,node)
                if key := virtual.collect(node,words,region,certain):
                    rows.append((node,region,certain,key))
            else:
                trace.case(node,words,region,certain)
    for node,region,certain,key in rows:
        if key is None:
            trace.check(v,node,virtual.lists,region,certain)
        else:
            virtual.check(v,node,key,region,certain)
