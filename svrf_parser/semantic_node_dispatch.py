"""Node-dispatch stage for semantic validation."""

from __future__ import annotations

from dataclasses import replace

from . import ast, layout_cell_lists, layout_exceptions, layout_preservation, layout_windows, net_ratio, result_magnification, rule_groups
from . import layer_map, layout_inputs, pin_reports, report_warnings, result_limits, result_reporting, results_database, rule_selection
from . import device_layers, layout_edits, lvs_devices, lvs_reduce, typed_directives, text_controls, virtual_connect
from .boolean_geometry import validate_and
from .command_dictionary import RECOVERY_COMMANDS, SINGLE_SETTINGS, match_words, valid_quoted_operand
from .density import validate_fields as validate_density_fields
from .dfm_select import OP as SELECT_SECONDARY, validate_select
from .dfm_histogram import OP as HISTOGRAM, validate_histogram
from . import array_region, critical_area, dfm_analyze, dfm_copy, dfm_or, dfm_pitch, directional_grid, offgrid, path_check, text_selection, via_redundancy
from . import dfm_geometry, dfm_property, dfm_read, dfm_size, dfm_wrap, polygon_merge_state, transition_checks
from .numeric_expression import constant_number
from .scalar_values import remember_variable, scoped_lookup, shadow_property_terminals
from .geometry_measure import validate_align, validate_cog, validate_convex
from . import layout_extents, transforms
from . import dfm_edge_geometry, edge_selection
from . import dfm_or_edge, dfm_partition, dfm_polygon_edits, dfm_shift
from . import dimensional_operands, directional_sizing, extents, neighbor, single_layer_selection, width_selection
from .sizing import validate_size
from . import dfm_fill, dfm_random, dfm_rectangles, dfm_space, rectangles, rectangle_enclosure
from .measurement_table import validate_grow, validate_measurement
from .dfm_voltage import OPS as VOLTAGE_OPS, validate_voltage
from .dfm_defaults import matches_defaults
from .dfm_database import validate as validate_database
from .semantic_pex_thickness import record_thickness
from .semantic_original_layers import validate_definition
from .operation_schema import OPERATION_SCHEMA_REGISTRY
from .semantic_dfm import validate_fill_shape, validate_optimize_spec
from .name_syntax import decimal_layer, in_layer_range
from .semantic_rdb import validate_rdb, validate_rdb_default, validate_rdb_mapping
from .symbol_availability import Availability
from .semantic_directives import _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS, _DIRECTIVE_MIN_ARGUMENTS
from .semantic_drc_rules import (
    DRCOP_MIN_CONSTRAINTS,
    DRCOP_MIN_MODIFIERS,
    DRCOP_MIN_OPERANDS,
    DRCOP_MAX_OPERANDS,
    WITH_OPS,
)
from .semantic_symbols import (
    _collect_property_function_source_placeholders,
    _collect_property_modifier_placeholders,
    _collect_statement_placeholders,
    _directive_argument_skip_indexes,
    _normalized_scope_name,
    _PROPERTY_BLOCK_IMPLICIT_TERMINALS,
    prepare_local_layers,
)

_PATTERN_REPORT = ("DFM", "PATTERN", "MATCH", "REPORT")


def _validate_cell_filters(validator, node):
    filters = [m for m in node.modifiers if isinstance(m, ast.CellFilter)]
    keys = {m.kind if isinstance(m, ast.CellFilter) else m for m in node.modifiers if isinstance(m, (str, ast.CellFilter))}
    if not node.operands or len(node.operands) == 1 and "LIST" not in keys:
        validator.error("semantic.cell.selector", "Expected an input layer and cell names or LIST", node)
    match = bool(keys & {"WITH MATCH", "WITH MATCH GOLDEN"})
    distance = bool(keys & {"OVER", "UNDER"})
    layer = bool(keys & {"WITH LAYER", "WITH LAYER HIER", "NOT WITH LAYER"})
    text = any(k.startswith("WITH_TEXT") for k in keys)
    placement = listed = negative = False
    for m in filters:
        k = m.kind
        problem = None
        if k == "LIST":
            if listed or len(node.operands) > 1:
                problem = "Specify one LIST instead of explicit cell names"
            listed = True
        elif k in {"INSIDE PLACEMENT", "NOT INSIDE PLACEMENT"}:
            if match or distance or layer or text or "PRIMARY ONLY" in keys:
                problem = "Placement selection is incompatible with another filter"
            placement = True
        elif k in {"WITH PLACEMENT PROPERTY", "NOT WITH PLACEMENT PROPERTY"} and not placement:
            problem = "Placement properties require a preceding placement selection"
        elif k in {"WITH PROPERTY", "NOT WITH PROPERTY"}:
            if match or distance:
                problem = "Geometry properties cannot be combined with matching, UNDER or OVER"
            elif k == "NOT WITH PROPERTY" and negative:
                problem = "NOT WITH PROPERTY may appear only once"
            negative |= k == "NOT WITH PROPERTY"
        elif k.startswith("WITH_TEXT") and match:
            problem = "Text selection cannot be combined with matching"
        elif node.op == "NOT INSIDE CELL" and k in {"WITH LAYER", "WITH LAYER HIER", "NOT WITH LAYER"} and len(m.arguments) > 1:
            validator.error("semantic.cell.filter_layer_count", "Expected one filter layer", m.arguments[1])
        if problem:
            validator.error("semantic.cell.filter_conflict", problem, m)


def _expand_edge_fields(validator, node):
    # BY alone covers both sides; EXTEND BY only changes the endpoints.
    used = 0
    direction = 3
    for field in node.modifiers:
        if isinstance(field, str):
            direction = {"INSIDE": 1, "OUTSIDE": 2, "EXTEND": 0}.get(field, 3)
        elif isinstance(field, tuple) and field[0] in ("BY", "BY FACTOR"):
            if used & direction:
                validator.error("semantic.expand_edge.direction", "Repeated expansion direction", node)
                return
            used |= direction
            if direction:
                amount = constant_number(field[1])
                if amount is not None and amount < 0:
                    validator.error("semantic.expand_edge.distance", "Expected a nonnegative expansion", field[1])
            direction = 3
    if not used:
        validator.error("semantic.drc.missing_modifier", "EXPAND EDGE requires an expansion amount", node)


def validate_semantic_node(validator, node, scope, pending):
    """Validate one AST node by dispatching to the appropriate semantic rule."""

    if not isinstance(node, ast.AstNode):
        return
    if isinstance(node, ast.PexThickness):
        record_thickness(validator, node, scope)
        return
    if isinstance(node, ast.UnaryOp) and node.op == "NOT":
        validator._validate_value(node, scope, context="layer")
        return
    if (isinstance(node, (ast.VoltageLayer, ast.VoltageParameters, ast.VoltageOption, ast.GeometryOption, ast.DensityDimensions, ast.SizeRestriction))
            or isinstance(node, ast.ConstrainedExpr) and isinstance(node.expr, ast.UnaryOp) and node.expr.op == "ANGLE"
            or isinstance(node, ast.UnaryOp) and node.op in {"ANGLE", "PUSH", "COPY"}
            or isinstance(node, ast.ConstrainedExpr) and isinstance(node.expr, ast.BinaryOp) and node.expr.op in edge_selection.MODES
            or isinstance(node, ast.BinaryOp) and (node.op == "STAMP" or node.op in edge_selection.MODES)):
        validator._validate_value(node, scope)
        return

    if isinstance(node, ast.ErrorNode):
        validator.error(
            "semantic.error_node",
            node.message or "Recovered parser error",
            node,
        )
        return

    if isinstance(node, ast.Define):
        if not node.name or node.name == "$":
            validator.error("semantic.define.missing_name", "Missing #DEFINE name", node)
        else:
            scope.define_preprocessor(node.name)
        validator._validate_value(node.value, scope)
        return

    if isinstance(node, ast.IfDef):
        if isinstance(node, ast.GridDirectionChoice):
            directional_grid.validate_choice(validator, node, scope)
        if not node.name or node.name == "$":
            validator.error(
                "semantic.ifdef.missing_name",
                "Missing preprocessor symbol name",
                node,
            )
        arms = []
        for side, body in ((True, node.then_body), (False, node.else_body)):
            child = scope.child((id(node), side))
            guards = validator.symbol_table.guards
            if guards and guards.resolve(child.branch_path) is None:
                continue
            for name in _collect_statement_placeholders(body, include_conditionals=False):
                child.define_placeholder(name)
            arms.append((body, child))
        if arms:
            pending.append(("merge_branches", (scope, [child for _, child in arms])))
            for body, child in reversed(arms):
                validator._push_statement_tasks(pending, body, child)
        return

    if isinstance(node, ast.Include):
        if not node.path:
            validator.error("semantic.include.empty_path", "INCLUDE path is empty", node)
        return

    if isinstance(node, ast.TvfScript) and node.parse_status != "literal":
        # A bracketed PERC user program is data for CMACRO, not a TVF rule deck.
        if not (scope.macro_owner and node.content.startswith("[")):
            validator.error("semantic.tvf.incomplete", "Cannot validate unevaluated TVF commands", node._tail_site or node)
    if isinstance(node, (ast.EncryptedBlock, ast.TvfScript)):
        if node.body:
            validator._push_statement_tasks(pending, node.body, scope)
        return

    if isinstance(node, ast.DfmSpec):
        if node.kind == "RANDOM" and node.variant == "SPOT FAULT":
            dfm_random.validate(validator, node, scope)
            return
        if node.kind == "PATTERN MATCH":
            scope.pattern_maps.add(_normalized_scope_name(node.name))
        elif node.kind == "VIA" and node.variant in {"REDUNDANCY", "REDUNDANCY COUNT"}:
            via_redundancy.record(validator, node, scope, definition=True)
        else:
            validate_fill_shape(validator, node)
            if node.kind == "OPTIMIZE" and not node.variant:
                validate_optimize_spec(validator, node)
            if node.kind == "FILL" and node.variant in {"", "SHAPE"}:
                dfm_fill.record(validator, node, scope)
            scope.define_placeholder(node.name)
            if node.kind == "VIA" and not node.variant:
                via_redundancy.record_transition(validator, node.name, None, scope)
        if node.kind == "OPTIMIZE" and node.variant == "DATA":
            for clause in node.body:
                if not isinstance(clause, ast.DfmClause) or clause.keywords not in (["WINDOW"], ["STEP"]):
                    continue
                # BACKUP and SMOOTH are trailing options in this clause, not dimensions.
                count = 0
                for field in clause.arguments:
                    if isinstance(field, ast.LayerRef) and field.name in {"BACKUP", "SMOOTH"}:
                        break
                    count += 1
                if count not in (1, 2):
                    validator.error("semantic.directive.argument_shape", "Expected one or two dimensions",
                                    clause.arguments[2] if count > 2 else clause)
        optimize_data = (node.kind, node.variant) == ("OPTIMIZE", "DATA")
        if optimize_data or (node.kind == "FILL" and not node.variant):
            # Only the density expression sees the implicit fill layer.
            formula_scope = scope.child()
            formula_scope.define_layer("_FILL_")
            for arg in node.arguments:
                if optimize_data and isinstance(arg, ast.Constraint) and isinstance(arg.value, ast.StringLiteral):
                    continue  # A quoted bound is a polygon property, not a scalar variable.
                validator._validate_value(arg, formula_scope if isinstance(arg, ast.BracketExpr) else scope)
        else:
            validator._validate_value(node.arguments, scope)
        validator._push_statement_tasks(pending, node.body, scope)
        return

    if isinstance(node, ast.LocalSvrf):
        validator._validate_local_svrf(node, scope)
        return

    if isinstance(node, ast.PercLoad):
        validator.has_perc_pattern = True
        validator.typed_families.add(typed_directives.perc_groups)
        validator._push_statement_tasks(pending, node.body, scope)
        return

    if isinstance(node, ast.DfmClause):
        if node.keywords == ["LAYER_MAP_SPEC"]:
            target, = node.arguments
            name = target.value
            if ((scope.macro_owner is None or name.upper() not in scope.macro_owner.params)
                    and scope.availability(("pattern_maps",), name) != Availability.DEFINITE
                    and not validator._warn_conditional_symbol(("pattern_maps",), name, target, scope)):
                validator.warning("semantic.dfm.unknown_pattern_map", f"Unknown pattern layer map {name}", target,
                                  metadata={"symbol": name})
            return
        if node.keywords == ["MAGNIFICATION"]:
            value, = node.arguments
            if isinstance(value, ast.NumberLiteral) and value.value <= 0:
                validator.error("semantic.drc.geometry_value", "Pattern magnification must be positive", value)
            validator._validate_value(value, scope, context="scalar")
            return
        if node.keywords in (["ENC1"], ["ENC2"]):
            for value in node.arguments:
                if isinstance(value, ast.NumberLiteral) and value.value < 0:
                    validator.error("semantic.dfm.via_dimension", "Via enclosure cannot be negative", value)
        validator._validate_value(node.arguments, scope)
        return

    if isinstance(node, ast.RdbLayerMapping):
        validate_rdb_mapping(validator, node, scope)
        return
    if isinstance(node, ast.RdbLayoutHeader):
        if node.destination.kind == "DEFAULT":
            validate_rdb_default(validator, node.destination, node.format, scope)
        return
    if isinstance(node, ast.PatternMapEntry):
        target = node.layout if node.layout is not None else node.pattern
        if isinstance(target, ast.NumberLiteral):
            return  # A raw layout layer number does not need a named LAYER declaration.
        name = target.name if isinstance(target, ast.LayerRef) else target.value
        if (not (name.isascii() and name.isdigit()) and not scope.knows_layer_like(name)
                and not validator._warn_conditional_symbol(("layers",), name, target, scope)):
            validator.warning("semantic.dfm.unknown_layout_layer", f"Unknown mapped layout layer {name}", target,
                              metadata={"symbol": name})
        return

    if isinstance(node, ast.Directive):
        before = len(validator.diagnostics)
        keyword_tuple = tuple(node.keywords)
        if keyword_tuple == ("LVS", "GROUND", "NAME"):
            scope.define_placeholder("LVS_GROUND_NAME")
        elif keyword_tuple == ("LVS", "POWER", "NAME"):
            scope.define_placeholder("LVS_POWER_NAME")
        if keyword_tuple == ("PERC", "PATTERN", "PATH"):
            validator.has_perc_pattern = True
        if keyword_tuple in typed_directives.perc_voltage_limit.ENABLE_HEADS:
            validator.typed_families.add(typed_directives.perc_voltage_limit)
        if keyword_tuple[:3] == typed_directives.input_flags.PATH:
            validator.typed_families.add(typed_directives.input_flags)
        if family := typed_directives.family_for(keyword_tuple, node.arguments):
            validator.typed_families.add(family)
            family.validate(validator, node, scope)
            return
        if keyword_tuple in device_layers.HEADS:
            device_layers.validate_directive(validator, node, scope)
            return
        if keyword_tuple in lvs_devices.HEADS:
            validator.comparison_rules.validate(validator, node, scope)
            return
        if lvs_reduce.applies(keyword_tuple):
            lvs_reduce.validate(validator, node)
            return
        if keyword_tuple in layout_edits.HEADS:
            validator.layout_edits.record(validator, node, keyword_tuple, scope)
            return
        if keyword_tuple in layout_edits.PRIMARIES or keyword_tuple == layout_edits.RENAME_ALL:
            validator.layout_edits.record(validator, node, keyword_tuple, scope)
        if keyword_tuple == ("LITHO", "FILE"):
            validator.litho.declare(validator, node, scope)
            return
        if keyword_tuple in virtual_connect.HEADS:
            from .configuration_macros import depends_on_formals
            if not depends_on_formals(node, scope.macro_owner):
                virtual_connect.validate(validator, node)
            return
        if keyword_tuple[:2] in layout_inputs.SYSTEMS:
            layout_inputs.validate_system(validator, node)
            return
        if keyword_tuple in layout_inputs.HEADS:
            layout_inputs.validate(validator, node, scope)
            return
        if keyword_tuple in pin_reports.HEADS:
            pin_reports.validate(validator, node, scope)
            return
        if keyword_tuple in rule_selection.HEADS:
            rule_selection.validate(validator, node, scope)
            return
        if keyword_tuple == report_warnings.HEAD:
            report_warnings.validate(validator, node, scope)
            return
        if keyword_tuple in result_limits.HEADS:
            result_limits.validate(validator, node, scope)
            return
        if keyword_tuple in results_database.HEADS:
            results_database.validate(validator, node)
            return
        if keyword_tuple in result_reporting.HEADS:
            result_reporting.validate(validator, node)
            return
        if keyword_tuple in layout_exceptions.HEADS:
            layout_exceptions.validate(validator, node, scope)
            return
        if keyword_tuple in result_magnification.HEADS:
            result_magnification.validate(validator, node, scope)
            return
        if keyword_tuple in layout_preservation.HEADS:
            layout_preservation.validate(validator,node,scope)
            return
        if keyword_tuple in layout_cell_lists.HEADS:
            validator.cell_lists.check(validator, node, scope)
            return
        if keyword_tuple in layout_windows.HEADS:
            layout_windows.validate(validator,node,scope)
            return
        if keyword_tuple in text_controls.HEADS:
            text_controls.validate(validator, node, scope)
            return
        if not scope.lexical_owners and keyword_tuple == ("#USING","REGEXP") and node.arguments == ["GROUP"]:
            validator.group_regex_paths.add(scope.branch_path)
        if keyword_tuple == ("DFM", "DATABASE"):
            validate_database(validator, node)
            return
        if keyword_tuple[:1] == ("LAYOUT",) and not scope.lexical_owners:
            words = [*node.keywords, *node.arguments]
            if words[:3] == ["LAYOUT", "PLACE", "CELL"]:
                validator.layout_place_paths.add(scope.branch_path)
        if keyword_tuple in {("LABEL", "ORDER"), ("DISCONNECT",)}:
            validator.needs_connectivity = True
            validator.tracks_connect_inputs |= keyword_tuple == ("LABEL", "ORDER")
            validator.has_extraction |= keyword_tuple == ("LABEL", "ORDER")
        if keyword_tuple == _PATTERN_REPORT and len(node.arguments) >= 2:
            if not scope.in_rule and scope.macro_owner is None:
                validator.error("semantic.dfm.report_scope", "Pattern match reports must appear in a rule check", node)
            elif not node.arguments[0] or not node.arguments[1]:
                validator.error("semantic.directive.invalid_value", "Expected a nonempty count layer and report filename", node)
            else:
                validator._warn_unknown_layer("semantic.dfm.unknown_count_layer", node.arguments[0], node, scope)
        min_args = _DIRECTIVE_MIN_ARGUMENTS.get(keyword_tuple)
        if min_args is not None and len(node.arguments) < min_args:
            joined = " ".join(node.keywords)
            validator.error(
                "semantic.directive.missing_argument",
                f"Directive {joined} requires at least {min_args} argument(s)",
                node,
            )
        else:
            allowed_counts = _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS.get(keyword_tuple)
            if allowed_counts is not None and len(node.arguments) not in allowed_counts:
                joined = " ".join(node.keywords)
                counts = ", ".join(str(count) for count in sorted(allowed_counts))
                validator.error(
                    "semantic.directive.argument_shape",
                    f"Directive {joined} expects argument count(s): {counts}",
                    node,
                )
        for index, argument in enumerate(node.arguments):
            if index in _directive_argument_skip_indexes(node):
                continue
            validator._validate_value(argument, scope)
        validator._validate_directive_arguments(node, scope)
        if len(validator.diagnostics) == before:
            words = [*node.keywords, *node.arguments]
            match = match_words(words)
            if (match and len(keyword_tuple) < match[1] < len(words) and type(words[match[1]]) is str
                    and words[match[1]] in {":", "::"}):
                match = None  # A qualified operand cannot complete the command head.
            # Free-form text is neither a netlist subcommand nor a unit quantity.
            elif (not match and (partial := RECOVERY_COMMANDS.get(keyword_tuple))
                    and not (node.arguments and (partial.route == "prefix" and partial.name not in {"LVS NETLIST", "UNIT"}
                                                 or partial.name == "LVS SPICE"))):
                missing = partial.min_args and not node.arguments
                validator.error("semantic.directive.missing_argument" if missing else "semantic.directive.invalid_value",
                                f"Incomplete or invalid command: {partial.name}", node)
            elif match and len(words) - match[1] < match[0].min_args:
                validator.error("semantic.directive.missing_argument",
                                f"{match[0].name} requires at least {match[0].min_args} argument(s)", node)
            elif match and match[0].route == "quoted":
                if len(words) - match[1] != 1:
                    validator.error("semantic.directive.argument_shape", "Expected exactly one quoted string", node)
                elif not valid_quoted_operand(match[0].name, words[-1]):
                    message = ("Expected a quoted version like v2020.1_2.3" if match[0].name == "SVRF VERSION"
                               else "Expected a quoted string for " + match[0].name)
                    validator.error("semantic.directive.invalid_value", message, node.argument_site(-1))
            elif match and match[0].route == "filename":
                if len(words) - match[1] != 1:
                    validator.error("semantic.directive.argument_shape","Expected exactly one filename",node)
                elif not isinstance(words[-1],str) or not words[-1]:
                    validator.error("semantic.directive.invalid_value","Expected a nonempty filename",node.argument_site(-1))
            elif match and match[0].name == "DFM DEFAULTS":
                changes = []
                if not matches_defaults(words[match[1]:], file_changes=changes):
                    validator.error("semantic.directive.invalid_value", "Invalid options for DFM DEFAULTS", node)
                else:
                    validator.layout_outputs.update(validator, scope, words[match[1]:], changes)
            if match and match[0].forms is not None:
                cmd, end = match
                args = tuple(w.upper() if type(w) is str else None for w in words[end:])
                if args not in cmd.forms:
                    code = ("missing_argument" if not args else
                            "argument_shape" if not any(len(f) == len(args) for f in cmd.forms) else "invalid_value")
                    validator.error("semantic.directive." + code, f"Invalid arguments for {cmd.name}", node)
            if match and match[0].name in SINGLE_SETTINGS and len(validator.diagnostics) == before:
                validator.single_settings[id(node)] = match[0].name
        if node.property_block is not None:
            validator._validate_value(node.property_block, scope.child())
        return

    if isinstance(node, ast.LayerDef):
        validate_definition(validator, node, scope)
        polygon_merge_state.remember(validator,node,scope)
        offgrid.remember_layer(validator, node, scope)
        validator.has_composite |= len(node.numbers) > 1
        scope.define_layer(node.name)
        return

    if isinstance(node, ast.LayerMap):
        layer_map.validate(validator, node)
        return

    if isinstance(node, ast.LayerAssignment):
        validator.has_assignment = True
        if node.expression is None:
            validator.error(
                "semantic.assignment.empty_expression",
                f"Assignment {node.name} has no expression",
                node,
            )
        else:
            validator.assignment_cycles.validate(validator, node, scope)
        polygon_merge_state.remember(validator,node,scope)
        offgrid.remember_layer(validator, node, scope)
        scope.define_layer(node.name)
        return

    if isinstance(node, ast.VariableDef):
        # A rule owns its layers, but VARIABLE belongs to the enclosing deck or DMACRO.
        owner = scope
        while owner.in_rule and owner.parent is not None:
            owner = owner.parent
        binding = owner if owner.branch_path == scope.branch_path else replace(owner, branch_path=scope.branch_path)
        polygon_merge_state.remember(validator, node, binding)
        remember_variable(validator, node, binding)
        for value in node.values:
            if not isinstance(value, ast.StringLiteral):
                validator._validate_value(value, scope)
        owner.define_variable(node.name, scope.branch_path)
        return

    if isinstance(node, ast.Group):
        polygon_merge_state.remember(validator,node,scope)
        offgrid.remember_layer(validator, node, scope)
        rule_groups.validate(validator, node, scope)
        scope.define_group(node.name)
        return

    if isinstance(node, ast.RuleCheckBlock):
        if not node.body:
            validator.warning(
                "semantic.rule.empty_body",
                f"Rule check {node.name} has an empty body",
                node,
            )
        elif not _rule_may_produce_output(node.body):
            validator.error(
                "semantic.rule.missing_output",
                f"Rule check {node.name} has no standalone result-producing layer operation",
                node,
            )
        scope.define_rule(node.name)
        rule_scope = scope.child(owner=node)
        rule_scope.in_rule = True
        validator.assignment_cycles.rule_owners.add(id(node))
        prepare_local_layers(rule_scope, node.body)
        validator._validate_value(node.comments, rule_scope)
        validator._push_statement_tasks(pending, node.body, rule_scope)
        return

    if isinstance(node, ast.Connect):
        validator.has_extraction = True
        validator.needs_connectivity |= node.soft
        validator.tracks_connect_inputs |= node.soft
        if not node.soft and (node.abut_also or node.link_name is not None):
            validator.error("semantic.connect.soft_option", "LINK and ABUT ALSO apply only to SCONNECT", node)
        if not node.soft and not node.layers:
            validator.error(
                "semantic.connect.too_few_layers",
                "CONNECT/SCONNECT requires at least one layer",
                node,
            )
        if not node.soft and len(node.layers) > 32:
            validator.error("semantic.connect.too_many_layers", "CONNECT permits at most 32 layers", node.layer_site(32))
        if node.soft:
            if len(node.layers) < 2:
                validator.error(
                    "semantic.connect.too_few_layers",
                    "SCONNECT requires an upper layer and at least one lower layer",
                    node,
                )
            if node.via_layer:
                if len(node.layers) > 33:
                    validator.error(
                        "semantic.connect.too_many_lower_layers",
                        "SCONNECT BY permits at most 32 lower layers",
                        node.layer_site(33),
                    )
                if node.abut_also:
                    validator.error(
                        "semantic.connect.invalid_abut",
                        "SCONNECT ABUT ALSO cannot be combined with BY",
                        node,
                    )
            elif len(node.layers) > 2:
                validator.error(
                    "semantic.connect.invalid_layer_count",
                    "SCONNECT without BY requires exactly one upper and one lower layer",
                    node.layer_site(2),
                )
        for i, layer in enumerate((*node.layers, node.via_layer)):
            if layer is None:
                continue
            via = i == len(node.layers)
            site = node.via_site() if via else node.layer_site(i)
            digits = decimal_layer(layer, site)
            if digits is None:
                validator._warn_unknown_layer("semantic.connect.unknown_via" if via else "semantic.connect.unknown_layer",
                                              layer, site, scope)
            elif not in_layer_range(digits):
                validator.error("semantic.connect.layer_number_range", "Original layer number must be between 0 and 1048575", site)
        return

    if isinstance(node, ast.Attach):
        validator.needs_connectivity = validator.tracks_connect_inputs = validator.has_extraction = True
        if not node.layer:
            validator.error(
                "semantic.attach.missing_layer",
                "ATTACH statement is missing a layer",
                node,
            )
        if not node.net:
            validator.error(
                "semantic.attach.missing_net",
                "ATTACH statement is missing its target layer",
                node,
            )
        return

    if isinstance(node, ast.TraceProperty):
        from .configuration_macros import depends_on_formals
        from .trace_property import validate
        if not depends_on_formals(node, scope.macro_owner):
            validate(validator, node)
        return

    if isinstance(node, ast.Device):
        if validator.expression_contexts and validator.expression_contexts.has_device_layer:
            validator.has_extraction = True
        if (
            node.device_name == "LAYER"
            and not node.seed_layer
            and not node.aux_layers
            and not node.pins
            and node.cmacro is None
        ):
            validator.error(
                "semantic.device_layer.missing_modifier",
                "DEVICE LAYER requires at least one layer or modifier argument",
                node,
            )
            return
        if not node.seed_layer:
            validator.error(
                "semantic.device.missing_seed",
                "DEVICE statement is missing a seed layer",
                node,
            )
        else:
            validator._warn_unknown_layer(
                "semantic.device.unknown_seed_layer",
                node.seed_layer,
                node.layer_site("seed_layer"),
                scope,
            )
        for i, pin in enumerate(node.pins):
            if isinstance(pin, tuple) and pin:
                validator._warn_unknown_layer("semantic.device.unknown_pin_layer", pin[0], node.layer_site("pins", i), scope)
        cmacro_arg_names = {
            _normalized_scope_name(argument)
            for argument in node.cmacro_args
            if isinstance(argument, str)
        }
        for i, aux in enumerate(node.aux_layers):
            if isinstance(aux, str) and not aux.startswith("["):
                if _normalized_scope_name(aux) in cmacro_arg_names:
                    continue
                validator._warn_unknown_layer(
                    "semantic.device.unknown_aux_layer",
                    aux,
                    node.layer_site("aux_layers", i),
                    scope,
                )
            else:
                validator._validate_value(aux, scope)
        if node.text_model_layer:
            validator._warn_unknown_layer("semantic.device.unknown_text_layer", node.text_model_layer,
                                          node.layer_site("text_model_layer"), scope)
        for i, layer in enumerate(node.text_property_layers):
            validator._warn_unknown_layer("semantic.device.unknown_text_layer", layer,
                                          node.layer_site("text_property_layers", i), scope)
        if node.signature:
            for i, layer in enumerate(node.signature[1]):
                validator._warn_unknown_layer("semantic.device.unknown_signature_layer", layer,
                                              node.layer_site("signature", i), scope)
        if not node.pins and node.cmacro is None:
            validator.warning(
                "semantic.device.no_pins",
                "DEVICE statement has no parsed pins",
                node,
            )
        if node.cmacro:
            validator._validate_macro_reference(node.cmacro, node, scope, device=True)
        for layer in node.annotation_layers:
            validator._warn_unknown_layer("semantic.device.unknown_annotation_layer", layer.name, layer, scope)
        if isinstance(node.property_specification, ast.DeviceParameters):
            spec = node.property_specification
            element = (node.device_type or node.device_name or "").upper()
            if not (scope.macro_owner and element in scope.macro_owner.params):
                if element not in {"C", "D", "R", "MN", "MP", "MD", "ME"}:
                    validator.error("semantic.device.parameter_type", "This device has no numeric parameter set", spec)
                elif element != "D":
                    limit = 2 if element == "C" else 1
                    if len(spec.values) > limit:
                        validator.error("semantic.device.parameter_count", "Too many numeric device parameters", spec.values[limit])
            validator._validate_value(spec.values, scope, context="scalar")
        if node.programs:
            inputs = scope.child(owner=node)
            for pin in node.pins:
                if isinstance(pin, tuple) and len(pin) == 2 and pin[1]:
                    inputs.define_placeholder(pin[1])
            primary = node.property_specification
            if node.annotation_program is not None:
                # Only declared properties cross the boundary, not local calculations.
                annotation = inputs.child()
                for layer in node.annotation_layers:
                    annotation.define_placeholder(layer.name)
                if isinstance(primary, ast.PropertyBlock):
                    for name in primary.properties:
                        annotation.define_placeholder(name)
                    prepare_local_layers(annotation, primary.body, declarations_only=True)
                pending.append(("node", (node.annotation_program, annotation)))
            if isinstance(primary, ast.PropertyBlock):
                pending.append(("node", (primary, inputs)))
        return

    if isinstance(node, ast.DMacro):
        scope.define_macro(node.name)
        body_scope = scope.child(owner=node)
        body_scope.macro_owner = node
        if len(set(node.params)) != len(node.params):
            validator.error("semantic.macro.duplicate_parameter", "DMACRO parameter names must be distinct", node)
        # Macro bodies are expanded at invocation, not at their declaration.
        body_scope.defer_variable_order = True
        for param in node.params:
            body_scope.define_placeholder(param)
        prepare_local_layers(body_scope, node.body)
        validator._push_statement_tasks(pending, node.body, body_scope)
        return

    if isinstance(node, ast.MacroCall):
        validator.assignment_cycles.call(node, scope)
        if node.kind == "FMACRO":
            validator.fmacro_calls.append((node, scope.branch_path))
        validator._validate_macro_reference(node.name, node, scope)
        return

    if isinstance(node, ast.PropertyBlock):
        property_scope = scope.child(owner=node)
        if len({name.upper() for name in node.properties}) < len(node.properties):
            validator.error("semantic.device.duplicate_property", "Duplicate name in PROPERTY list", node)
        for control in node.controls:
            if isinstance(control, ast.DeviceSelect):
                for layer in control.layers:
                    validator._warn_unknown_layer("semantic.device.unknown_selection_layer", layer.name, layer, scope)
        for name in node.properties:
            property_scope.define_placeholder(name)
        prepare_local_layers(property_scope, node.body)
        for name in _PROPERTY_BLOCK_IMPLICIT_TERMINALS:
            property_scope.define_placeholder(name)
        terminals = (*node.properties, *_PROPERTY_BLOCK_IMPLICIT_TERMINALS)
        shadow_property_terminals(validator, property_scope, terminals)
        polygon_merge_state.remember_terminals(validator, property_scope, terminals)
        validator._push_statement_tasks(pending, node.body, property_scope)
        return

    if isinstance(node, ast.IfExpr):
        validator._validate_if_expr(node, scope, pending)
        return

    if isinstance(node, ast.DRCOp):
        if node.op == device_layers.OP and node.modifiers:
            device_layers.validate_operation(validator, node, scope, pending)
            return
        if node.op == directional_grid.OP:
            directional_grid.validate(validator, node, scope)
        if node.op == "OFFGRID":
            offgrid.validate(validator, node, scope)
        if node.op == "SIZE":
            validate_size(validator, node, scope)
        if node.op == dfm_size.OP:
            dfm_size.validate(validator, node, scope)
        if node.op in dfm_geometry.OPS:
            dfm_geometry.validate(validator, node, scope)
        if node.op in directional_sizing.OPS:
            directional_sizing.validate(validator, node, scope)
        if node.op == "EXTENTS":
            extents.validate(validator, node, scope)
        if node.op in width_selection.OPS:
            width_selection.validate(validator, node, scope)
        if node.op in edge_selection.MODES:
            edge_selection.validate_layers(validator, node, scope)
            if node.op in edge_selection.COUNT:
                edge_selection.validate_bounds(validator, node.constraints, scope)
        if node.op in single_layer_selection.OPS:
            single_layer_selection.validate(validator, node, scope)
        if node.op in neighbor.OPS:
            neighbor.validate(validator, node, scope)
        if node.op == HISTOGRAM:
            validate_histogram(validator, node, scope)
        if node.op == critical_area.OP:
            critical_area.validate(validator,node)
        if node.op == dfm_analyze.OP:
            dfm_analyze.validate(validator,node,scope)
        if node.op in dfm_property.OPS:
            dfm_property.validate(validator,node,scope)
        if node.op in dfm_property.PROPERTY_FAMILIES:
            dfm_property.validate_virtual_inputs(validator,node,scope)
        if node.op == rectangles.FILL:
            rectangles.validate_fill(validator,node,scope)
        if node.op == dfm_rectangles.RECTANGLES:
            dfm_rectangles.validate(validator, node, scope)
        if node.op == rectangle_enclosure.OP:
            rectangle_enclosure.validate(validator, node, scope)
        if node.op == dfm_space.OP:
            dfm_space.validate(validator, node, scope)
        if node.op == dfm_fill.OP:
            dfm_fill.validate(validator, node, scope)
        if node.op == dfm_random.OP:
            dfm_random.validate_caf(validator, node, scope)
        if node.op == "DFM EXTEND" and node.operands:
            via_redundancy.record_extend(validator, node, scope)
        if node.op in dfm_polygon_edits.OPS:
            dfm_polygon_edits.validate(validator, node, scope)
        if node.op == dfm_partition.OP:
            dfm_partition.validate(validator, node, scope)
        if node.op == dfm_or_edge.OP:
            dfm_or_edge.validate(validator, node, scope)
        if node.op == dfm_shift.OP:
            dfm_shift.validate(validator, node, scope)
        if node.op == "DFM CONTOUR" and len(node.operands) == 2:
            via_redundancy.record_contour(validator, node, scope)
        if node.op == dfm_copy.OP:
            offgrid.copy_kind(validator, scope, node, validator.error)
        if node.op == dfm_or.OP:
            dfm_or.result_kind(validator, scope, node, report=True)
        if node.op in via_redundancy.OPS:
            via_redundancy.validate(validator, node, scope)
        if node.op == array_region.OP:
            array_region.validate(validator, node)
        if node.op == dfm_pitch.OP:
            dfm_pitch.validate(validator, node, scope)
        if node.op == dfm_wrap.OP:
            dfm_wrap.validate(validator,node,scope)
        if node.op == transition_checks.OP:
            transition_checks.validate(validator,node,scope)
        if node.op in {dfm_read.OP,dfm_read.TEXT}:
            dfm_read.validate(validator,node,scope)
        if node.op == "PUSH" and node.operands:
            from .push import validate_input
            validate_input(validator, node.operands[0], scope)
        if node.op == "PATHCHK":
            path_check.validate(validator, node, scope)
        if node.op in rectangles.OPS or node.op in rectangles.ENCLOSE_OPS:
            rectangles.validate_rectangle(validator, node)
        if node.op in net_ratio.OPS:
            net_ratio.validate_ratio(validator, node, scope)
        if node.op == "NET AREA":
            if len(node.operands) > 1:
                validator.error("semantic.net_area.arity", "NET AREA takes one layer", node.operands[1])
            lookup = scoped_lookup(validator.scalar_values, scope, validator.symbol_table.guards)
            for bound in node.constraints:
                value = constant_number(bound.value, lookup=lookup)
                if value is not None and value < 0:
                    validator.error("semantic.net_area.range", "Expected a nonnegative net area", bound.value)
        if node.op in dimensional_operands.OPS:
            dimensional_operands.validate(validator, node)
        if node.op == SELECT_SECONDARY:
            validate_select(validator, node, scope)
            return
        if node.op == "DFM ALIGN":
            validate_align(validator, node)
        if node.op in transforms.OPS:
            transforms.validate(validator, node, scope)
        if node.op in layout_extents.OPS:
            layout_extents.validate(validator, node, scope)
        if node.op in dfm_edge_geometry.OPS:
            dfm_edge_geometry.validate(validator, node, scope)
        if node.op == "DFM GROW":
            validate_grow(validator, node, scope)
        if node.op in {"DFM MEASURE", "TDDRC"}:
            validate_measurement(validator, node, scope)
        if node.op == "DFM COG":
            validate_cog(validator, node)
        if node.op == "CONVEX EDGE":
            validate_convex(validator, node)
        if node.op in {"DENSITY", "DENSITY CONVOLVE"}:
            validate_density_fields(validator, node, scope=scope)
        if node.op == "AND":
            validate_and(validator, node, scope)
        if node.op in {"INSIDE CELL", "NOT INSIDE CELL"}:
            _validate_cell_filters(validator, node)
        if node.modifiers and isinstance(node.modifiers[0], (ast.RdbDestination, ast.RdbLayoutChoice)):
            validate_rdb(validator, node, scope)
            return
        contract = OPERATION_SCHEMA_REGISTRY.contract_for(node.op)
        if contract and contract.positive_scalar_groups:
            values = dict(node.modifiers)
            for group in contract.positive_scalar_groups:
                if group.default_variable and group.keys[0] not in values and not scope.knows_variable(group.default_variable):
                    validator.error("semantic.drc.missing_modifier", f"Expected {group.keys[0]} or VARIABLE {group.default_variable}", node)
            for key, value in values.items():
                if isinstance(value, ast.NumberLiteral) and value.value <= 0:
                    validator.error("semantic.drc.geometry_value", f"{key} must be positive", value)
        if node.op in VOLTAGE_OPS:
            validate_voltage(validator, node, scope)
        if (
            node.op in WITH_OPS
            and not node.operands
            and not node.constraints
            and not node.modifiers
        ):
            validator.error(
                "semantic.drc.with_empty",
                f"{node.op} requires an operand, constraint, or modifier",
                node,
            )
        if node.op in text_selection.OPS:
            text_selection.validate(validator, node, scope)
        min_operands = DRCOP_MIN_OPERANDS.get(node.op)
        if min_operands is not None and len(node.operands) < min_operands:
            validator.error(
                "semantic.drc.missing_operand",
                f"{node.op} requires at least {min_operands} operand(s)",
                node,
            )
        maximum = DRCOP_MAX_OPERANDS.get(node.op)
        if maximum is not None and len(node.operands) > maximum:
            validator.error(
                f"semantic.{node.op.lower().replace(' ', '_')}.arity",
                f"{node.op} takes at most {maximum} operands",
                node.operands[maximum],
            )
        if node.operands and node.op == "EXPAND EDGE":
            _expand_edge_fields(validator, node)
        if node.operands and node.op == "DFM NARAC":
            if not node.modifiers:
                validator.error("semantic.drc.missing_modifier", "DFM NARAC requires BY property", node)
            elif (len(node.modifiers) != 1 or not isinstance(node.modifiers[0], tuple)
                  or node.modifiers[0][0] != "BY"):
                validator.error("semantic.dfm.narac_property", "Expected a single BY property", node)
        min_constraints = DRCOP_MIN_CONSTRAINTS.get(node.op)
        if min_constraints is not None and len(node.constraints) < min_constraints:
            validator.error(
                "semantic.drc.missing_constraint",
                f"{node.op} requires at least {min_constraints} constraint(s)",
                node,
            )
        if node.op == "DEVICE LAYER" and not node.operands and not node.modifiers:
            validator.error(
                "semantic.device_layer.missing_modifier",
                "DEVICE LAYER requires at least one layer or modifier argument",
                node,
            )
        min_modifiers = DRCOP_MIN_MODIFIERS.get(node.op)
        if (
            min_modifiers is not None
            and len(node.modifiers) < min_modifiers
            and not (node.op == "DEVICE LAYER" and not node.operands and not node.modifiers)
        ):
            validator.error(
                "semantic.drc.missing_modifier",
                f"{node.op} requires at least {min_modifiers} modifier(s)",
                node,
            )
        op_scope = scope
        if node.op.startswith("DFM PROPERTY ") and node.op not in dfm_property.OPS:
            op_scope = scope.child()
            for name in _collect_property_modifier_placeholders(node.modifiers):
                op_scope.define_placeholder(name)
            for name in _collect_property_function_source_placeholders(
                [node.constraints, node.modifiers]
            ):
                op_scope.define_placeholder(name)
        # Stack order preserves operands, then constraints, then modifiers.
        values = []
        modifier_context = "scalar" if contract and contract.positive_scalar_groups else "generic"
        for modifier in reversed(node.modifier_nodes):
            formula = isinstance(modifier.value, ast.BracketExpr) and (node.op in {"DENSITY", "DENSITY CONVOLVE"} or node.op in net_ratio.OPS)
            role = "measurement_value" if formula else modifier_context
            values.append((modifier, role))
        values.append((node.constraints, "generic"))
        values.append((node.operands, "generic"))
        pending.append(("values", (values, op_scope)))
        return

    if isinstance(node, ast.StringLiteral):
        if validator.expression_context_for(node, "generic") == "rule_body_operation":
            validator._validate_value(node, scope)
        return

    if isinstance(node, ast.LayerRef):
        validator._warn_unknown_reference(
            "semantic.reference.undefined",
            node.name,
            node,
            scope,
        )
        return

    if isinstance(node, ast.VarRef):
        if not scope.knows_variable(node.name) and not validator._warn_conditional_symbol(
            ("variables",), node.name, node, scope, context="scalar",
        ):
            validator.warning(
                "semantic.varref.undefined",
                f"Description variable reference ^{node.name} has no matching VARIABLE",
                node,
                metadata={"symbol": node.name},
            )
        return

    for _, value in node.iter_fields(include_position=False):
        validator._validate_value(value, scope)


def _rule_may_produce_output(statements):
    pending = list(statements)
    while pending:
        statement = pending.pop()
        if isinstance(statement, (ast.Expression, ast.MacroCall)):
            return True
        if isinstance(statement, ast.Directive) and tuple(statement.keywords) == _PATTERN_REPORT:
            return True
        if isinstance(statement, ast.IfDef):
            pending.extend(statement.then_body)
            pending.extend(statement.else_body)
        elif isinstance(statement, ast.IfExpr):
            pending.extend(statement.then_body)
            pending.extend(statement.else_body)
            for _, body in statement.elseifs:
                pending.extend(body)
        elif isinstance(statement, ast.EncryptedBlock):
            if statement.parse_status == "opaque":
                return True
            pending.extend(statement.body)
    return False
