"""Expression context annotation for semantic validation."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import ast, dfm_analyze, dfm_fill, dfm_property, dfm_space, directional_grid, edge_selection, measurement_formula, net_ratio, offgrid, rectangle_enclosure
from . import dfm_or_edge, dfm_partition, dfm_polygon_edits, dfm_shift
from . import dfm_edge_geometry, layout_exceptions, layout_extents, layout_preservation, layout_windows, rectangles, result_magnification, transforms, measurement_table
from . import layout_inputs, pin_reports, report_warnings, result_limits, result_reporting, results_database, rule_selection
from . import virtual_connect
from .name_syntax import ascii_name_key
from .cell_selection import argument_role
from .command_dictionary import GEOMETRY_TOLERANCES, PRECISION_HEADS
from .database_units import precision_name
from .layout_cell_lists import HEADS as CELL_LIST_HEADS
from . import device_layers, layout_edits, lvs_devices, lvs_pin_controls, lvs_reduce, typed_directives, text_controls
from .property_fields import value_fields
from .measurement_fields import option_role
from . import dfm_geometry, dfm_rectangles, dfm_size, dfm_wrap, directional_sizing, extents, neighbor, single_layer_selection, sizing, transition_syntax, width_selection
from .dfm_voltage import children as voltage_children
from .modifiers import NamedModifier, RawModifier, as_modifier
from .operation_schema import LENGTH_SELECTIONS, OPERATION_SCHEMA_REGISTRY
from .rdb_def import def_fields

LAYER_EXPRESSION = "layer_expression"
SCALAR_EXPRESSION = "scalar_expression"
DIRECTIVE_ARGUMENT = "directive_argument"
PROPERTY_EXPRESSION = "property_expression"
RULE_BODY_OPERATION = "rule_body_operation"
LITERAL_STRING = "literal_string"

_SCALAR_CONTEXTS = frozenset({SCALAR_EXPRESSION, DIRECTIVE_ARGUMENT})
_LAYER_CONTEXTS = frozenset({LAYER_EXPRESSION, PROPERTY_EXPRESSION, RULE_BODY_OPERATION})


def binary_child_contexts(op, parent, scalar, layer):
    if op == "?:":
        return scalar, parent  # The right child holds both result branches.
    if op == "STAMP" or op in edge_selection.MODES:
        return layer, layer
    if op in {"+", "-", "*", "/", "^", "%"}:
        return scalar, scalar
    return parent, parent


def unary_child_context(op, parent, scalar, layer):
    if op in {"COPY", "PUSH"}:
        return layer
    return scalar if op in {"+", "-", "~", "!"} else parent


@dataclass(slots=True)
class ExpressionContextAnnotations:
    """Context tags keyed by AST node identity."""

    _tags_by_id: dict[int, set[str]] = field(default_factory=dict)
    _prior_variables: set[str] = field(default_factory=set)
    scalar_bound_names: set[str] = field(default_factory=set)
    depth_names: set[str] = field(default_factory=set)
    top_cell_names: set[str] = field(default_factory=set)
    virtual_net_names: set[str] = field(default_factory=set)
    grid_layer_names: set[str] = field(default_factory=set)
    grid_shared: dict[int, list] = field(default_factory=dict)
    needs_database_units: bool = False
    has_property_merge: bool = False
    has_virtual_property_layer: bool = False
    has_device_layer: bool = False
    has_lvs_devices: bool = False
    has_lvs_pin_swaps: bool = False
    has_hcells: bool = False
    has_dfm_copy: bool = False
    has_dfm_or: bool = False
    has_preservation: bool = False
    has_result_controls: bool = False
    has_macro_numbers: bool = False
    has_length_selection: bool = False
    needs_selection_layer_kinds: bool = False

    def add(self, node, tag):
        if isinstance(node, ast.AstNode):
            self._tags_by_id.setdefault(id(node), set()).add(tag)

    def get(self, node):
        return frozenset(self._tags_by_id.get(id(node), ()))

    def semantic_context_for(self, node, fallback="generic"):
        tags = self.get(node)
        if LITERAL_STRING in tags:
            return "literal"
        if not tags:
            return fallback
        if fallback != "generic":
            return fallback
        if tags & _SCALAR_CONTEXTS:
            return "scalar"
        if RULE_BODY_OPERATION in tags:
            return "rule_body_operation"
        if PROPERTY_EXPRESSION in tags:
            return "property_expression"
        if tags & _LAYER_CONTEXTS:
            return "layer"
        return fallback


def annotate_expression_contexts(program):
    """Return expression context annotations for *program* without mutating it."""

    annotations = ExpressionContextAnnotations()
    pending = [("statement", stmt, "top") for stmt in reversed(getattr(program, "statements", ()))]
    visited = set()

    while pending:
        kind, node, context = pending.pop()
        if node is None:
            continue
        if isinstance(node, ast.MacroNumericArgument):
            annotations.has_macro_numbers = True
        if isinstance(node, (ast.AstNode, list, tuple)):
            visit_key = (kind, id(node), context)
            if visit_key in visited:
                continue
            visited.add(visit_key)
        if kind == "statement":
            _push_statement_contexts(pending, annotations, node, context)
            continue
        if kind == "value":
            _push_value_contexts(pending, annotations, node, context)

    annotations._prior_variables.clear()
    if annotations.grid_layer_names:
        annotations.needs_selection_layer_kinds = True  # Resolve copy and alias inputs before later grid consumers.
    return annotations


def _push_statement_contexts(pending, annotations, node, context):
    if isinstance(node, ast.TraceProperty):
        annotations.has_result_controls = True
    if isinstance(node, (ast.GeometryOption, ast.DensityDimensions, ast.DefectRadius, ast.SizeRestriction)):
        pending.append(("value", node, context))
        return
    if isinstance(node, ast.PexThickness):
        pending.extend((("value", node.body, SCALAR_EXPRESSION), ("value", node.value, SCALAR_EXPRESSION),
                        ("value", node.layer, LAYER_EXPRESSION)))
        return
    if isinstance(node, (ast.VoltageLayer, ast.VoltageParameters, ast.VoltageOption)):
        pending.append(("value", node, context))
        return
    if isinstance(node, ast.Expression):
        pending.append(("value", node, _statement_expression_context(context)))
        return
    if isinstance(node, ast.LayerAssignment):
        pending.append(("value", node.expression, _statement_expression_context(context)))
        return
    if isinstance(node, ast.VariableDef):
        annotations._prior_variables.add(node.name.upper())
        if not node.environment and len(node.values) == 1:
            rhs = node.values[0]
            if isinstance(rhs, ast.LayerRef):
                annotations.scalar_bound_names.add(rhs.name.upper())
            elif not isinstance(rhs, (ast.NumberLiteral, ast.StringLiteral)):
                annotations.scalar_bound_names.update(leaf.name.upper() for leaf in rhs.walk()
                                                     if isinstance(leaf, ast.LayerRef))
        pending.append(("value", node.values, SCALAR_EXPRESSION))
        return
    if isinstance(node, ast.DfmSpec):
        if node.kind == "RANDOM" and node.variant == "SPOT FAULT":
            for clause in reversed(node.body):
                for field in reversed(clause.arguments):
                    tag = LAYER_EXPRESSION if isinstance(field, ast.LayerRef) else LITERAL_STRING
                    pending.append(("value", field, tag))
            return
        pending.append(("value", node.arguments, LITERAL_STRING))
        first = len(pending)
        property_fill = False
        for clause in node.body:
            tag = context
            if node.kind == "FILL" and not node.variant and isinstance(clause, ast.DfmClause):
                if clause.keywords == ["INSIDE", "OF", "PROPLAYER"]:
                    property_fill = True
                elif property_fill and clause.keywords[0] in {"STEP", "DISPLACE", "OFFSET"}:
                    tag = PROPERTY_EXPRESSION
            pending.append(("statement", clause, tag))
        pending[first:] = reversed(pending[first:])
        return
    if isinstance(node, ast.DfmClause):
        scalar_heads = {"STEP", "DISPLACE", "OFFSET", "SETBACK", "WINDOW", "GWINDOW", "ALLOW", "ALLOWX", "ALLOWY",
                        "VIASHAPE", "ENC1", "ENC2", "MAGNIFICATION"}
        head = node.keywords[0] if node.keywords else ""
        argument_context = SCALAR_EXPRESSION if head in scalar_heads else LITERAL_STRING
        for index, argument in reversed(list(enumerate(node.arguments))):
            tag = argument_context
            if context == PROPERTY_EXPRESSION and isinstance(argument, ast.StringLiteral):
                tag = LITERAL_STRING
            if head in {"WINDOW", "GWINDOW", "STEP"}:
                if index > 0 and isinstance(argument, ast.LayerRef) and argument.name in {"BACKUP", "WRAP"}:
                    tag = LITERAL_STRING
                elif isinstance(argument, ast.AstNode):
                    annotations.scalar_bound_names.update(x.name.upper() for x in argument.walk()
                                                          if isinstance(x, ast.LayerRef))
            if (head in {"WINDOW", "STEP"} and index > 0 and index + 1 < len(node.arguments)
                    and isinstance(argument, ast.LayerRef) and argument.name == "SMOOTH"
                    and isinstance(node.arguments[index+1], ast.Constraint)):
                tag = LITERAL_STRING
            if tuple(node.keywords[:3]) == ("INSIDE", "OF", "LAYER"):
                tag = LAYER_EXPRESSION
            elif node.keywords == ["INSIDE", "OF", "PROPLAYER"] and index == 0:
                tag = LAYER_EXPRESSION
            elif head in {"SPACE", "SPACEX", "SPACEY", "SPACEXY"} and index == len(node.arguments) - 1:
                tag = LAYER_EXPRESSION
            pending.append(("value", argument, tag))
        return
    if isinstance(node, ast.PatternMapEntry):
        pending.append(("value", node.layout, LAYER_EXPRESSION))
        pending.append(("value", node.pattern, LITERAL_STRING))
        return
    if isinstance(node, ast.RdbLayerMapping):
        pending.append(("value", node.layer, LAYER_EXPRESSION))
        pending.append(("value", node.number, SCALAR_EXPRESSION))
        pending.append(("value", node.datatype, SCALAR_EXPRESSION))
        return
    if isinstance(node, ast.Directive):
        words = tuple(node.keywords)
        if words in (lvs_pin_controls.SWAP, lvs_pin_controls.PREFER_PORTS):
            annotations.has_lvs_pin_swaps = True
        if words in (("HCELL",), ("LVS", "BOX")):
            annotations.has_hcells = True
        if family := typed_directives.family_for(words, node.arguments):
            if family is typed_directives.pex_netlist:
                scale = family.format_scale(node)
                if isinstance(scale, ast.TraceName):
                    annotations.scalar_bound_names.add(scale.name.upper())
            if family is typed_directives.dfm_assert:
                annotations.needs_database_units = True
            if words in typed_directives.LAYER_KIND_HEADS:
                annotations.needs_selection_layer_kinds = True
            if words == ("DFM", "SPEC", "EXTEND"):
                pending.append(("value", node.arguments, DIRECTIVE_ARGUMENT))
            else:
                roles = {"scalar": SCALAR_EXPRESSION, "literal": LITERAL_STRING, "layer": LAYER_EXPRESSION,
                         "dfm_value": "dfm_value"}
                fields = (family.fields(node, annotations._prior_variables) if family is typed_directives.grid_resolution
                          else typed_directives.argument_roles(family, words, node))
                for role, item in fields:
                    if role == "scalar":
                        for ref in item.walk():
                            if isinstance(ref, ast.LayerRef):
                                annotations.scalar_bound_names.add(ref.name.upper())
                                if family in (typed_directives.layout_shapes, typed_directives.layout_coordinates):
                                    annotations.depth_names.add(ref.name.upper())
                    pending.append(("value", item, roles[role]))
            if node.property_block is not None:
                pending.append(("statement", node.property_block, PROPERTY_EXPRESSION))
            return
        if words in lvs_devices.HEADS:
            annotations.has_lvs_devices = True
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption):
                    annotations.add(arg, DIRECTIVE_ARGUMENT)
                    for field in arg.arguments:
                        pending.append(("value", field, LITERAL_STRING))
                else:
                    pending.append(("value", arg, LITERAL_STRING))
            return
        if lvs_reduce.applies(words):
            annotations.has_result_controls = True
            pending.append(("value", node.arguments, LITERAL_STRING))
            if node.property_block:
                pending.append(("statement", node.property_block, PROPERTY_EXPRESSION))
            return
        if words[:3] == virtual_connect.DEPTH or words[:4] == virtual_connect.BOX_COLON:
            annotations.has_result_controls = True
        if words in virtual_connect.HEADS:
            annotations.has_result_controls = True
            if words in (virtual_connect.NAME, virtual_connect.BOX_NAME):
                annotations.virtual_net_names.update(ascii_name_key(f.name) for f in virtual_connect.bare_nets(node))
            for f in node.arguments:
                if isinstance(f, ast.GeometryOption):
                    annotations.add(f, DIRECTIVE_ARGUMENT)
                    pending.append(("value", f.arguments, LITERAL_STRING))
                else:
                    pending.append(("value", f, LITERAL_STRING))
            return
        if words[:2] in layout_inputs.CONFIG_SYSTEMS:
            annotations.has_result_controls = True
        if words in layout_inputs.HEADS:
            annotations.has_result_controls = True
            if words in layout_inputs.PRIMARIES and node.arguments and isinstance(node.arguments[0], ast.TraceName):
                annotations.top_cell_names.add(node.arguments[0].name.upper())
            for f in node.arguments:
                if isinstance(f, ast.LayoutInputFile):
                    annotations.add(f, DIRECTIVE_ARGUMENT)
                    pending.append(("value", f.path, LITERAL_STRING))
                    for option in f.options:
                        annotations.add(option, DIRECTIVE_ARGUMENT)
                elif isinstance(f, ast.GeometryOption):
                    annotations.add(f, DIRECTIVE_ARGUMENT)
                elif words in layout_inputs.PATHS or words in layout_inputs.PRIMARIES or isinstance(f, ast.Include):
                    pending.append(("value", f, LITERAL_STRING))
            for _, value in layout_inputs.fields(node):
                annotations.scalar_bound_names.update(x.name.upper() for x in value.walk() if isinstance(x, ast.LayerRef))
                pending.append(("value", value, SCALAR_EXPRESSION))
            return
        if words in rule_selection.HEADS:
            for i, f in enumerate(node.arguments):
                layer = rule_selection.is_layer(words, i) and not (isinstance(f,ast.StringLiteral) and "*" in f.value)
                pending.append(("value", f, LAYER_EXPRESSION if layer else LITERAL_STRING))
            return
        if words in pin_reports.HEADS:
            annotations.has_result_controls = True
            for value in node.arguments:
                pending.append(("value", value, LITERAL_STRING))
            return
        if words == report_warnings.HEAD:
            annotations.has_result_controls = True
            for f in node.arguments:
                annotations.add(f, DIRECTIVE_ARGUMENT)
                if isinstance(f, ast.ReportWarningLimit):
                    for x in (f.maximum, f.max_labels):
                        if x is not None:
                            annotations.scalar_bound_names.update(n.name.upper() for n in x.walk() if isinstance(n, ast.LayerRef))
                            pending.append(("value", x, SCALAR_EXPRESSION))
                else:
                    pending.append(("value", f.arguments, LITERAL_STRING))
            return
        if words in result_limits.HEADS:
            annotations.has_result_controls = True
            for field in node.arguments:
                if isinstance(field, ast.GeometryOption):
                    annotations.add(field, DIRECTIVE_ARGUMENT)
                else:
                    annotations.scalar_bound_names.update(x.name.upper() for x in field.walk() if isinstance(x, ast.LayerRef))
                    pending.append(("value", field, SCALAR_EXPRESSION))
            return
        if words in results_database.HEADS or words in result_reporting.HEADS:
            if words not in result_reporting.REPORTS:
                annotations.has_result_controls = True
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption):
                    annotations.add(arg, DIRECTIVE_ARGUMENT)
                    pending.append(("value", arg.arguments, LITERAL_STRING))
                else:
                    pending.append(("value", arg, LITERAL_STRING))
            return
        if words == result_reporting.EXECUTE_ERC:
            annotations.has_result_controls = True
        if words in PRECISION_HEADS:
            for arg in node.arguments:
                if name := precision_name(arg):
                    annotations.scalar_bound_names.add(name.upper())
                    annotations.depth_names.add(name.upper())
        if words in layout_exceptions.HEADS or words in result_magnification.HEADS:
            annotations.has_result_controls = True
            scalars = set(map(id, layout_exceptions.scalars(node) if words in layout_exceptions.HEADS else
                              (x for _, x in result_magnification.fields(node))))
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption):
                    annotations.add(arg, DIRECTIVE_ARGUMENT)
                    values = arg.arguments
                else:
                    values = (arg,)
                for value in values:
                    scalar = id(value) in scalars
                    if scalar:
                        annotations.scalar_bound_names.update(x.name.upper() for x in value.walk() if isinstance(x, ast.LayerRef))
                    pending.append(("value", value, SCALAR_EXPRESSION if scalar else LITERAL_STRING))
            return
        if tuple(node.keywords) in layout_preservation.HEADS:
            annotations.has_preservation = True
            for arg in node.arguments:
                literal = isinstance(arg, ast.GeometryOption) or isinstance(arg, ast.StringLiteral) and "*" in arg.value
                pending.append(("value", arg, LITERAL_STRING if literal else LAYER_EXPRESSION))
            return
        if tuple(node.keywords) in layout_edits.HEADS:
            for layer, value in layout_edits.fields(node):
                pending.append(("value", value, LAYER_EXPRESSION if layer else LITERAL_STRING))
            return
        if words in device_layers.HEADS:
            pending.append(("value", node.arguments, LAYER_EXPRESSION))
            return
        if tuple(node.keywords) in text_controls.LAYERS:
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption):
                    annotations.add(arg, DIRECTIVE_ARGUMENT)
            for layer in text_controls.layers(node):
                pending.append(("value", layer, LAYER_EXPRESSION))
            return
        if tuple(node.keywords) in layout_windows.HEADS:
            roles = {"literal":LITERAL_STRING, "layer":LAYER_EXPRESSION, "scalar":SCALAR_EXPRESSION}
            for role, value in layout_windows.fields(node):
                if role == "scalar":
                    for x in value.walk():
                        if isinstance(x, ast.LayerRef):
                            annotations.scalar_bound_names.add(x.name.upper())
                            annotations.depth_names.add(x.name.upper())
                pending.append(("value",value,roles[role]))
            return
        if tuple(node.keywords) in CELL_LIST_HEADS:
            for arg in node.arguments:
                if isinstance(arg, ast.GeometryOption):
                    annotations.add(arg, DIRECTIVE_ARGUMENT)
                    pending.append(("value", arg.arguments, LAYER_EXPRESSION))
                else:
                    pending.append(("value", arg, LITERAL_STRING))
            return
        depth = tuple(node.keywords) in text_controls.DEPTHS
        scalar = tuple(node.keywords) in GEOMETRY_TOLERANCES or depth
        if scalar:
            for arg in node.arguments:
                for leaf in arg.walk():
                    if isinstance(leaf, ast.LayerRef):
                        annotations.scalar_bound_names.add(leaf.name.upper())
                        if depth:
                            annotations.depth_names.add(leaf.name.upper())
        pending.append(("value", node.arguments, SCALAR_EXPRESSION if scalar else DIRECTIVE_ARGUMENT))
        if node.property_block is not None:
            pending.append(("statement", node.property_block, PROPERTY_EXPRESSION))
        return
    if isinstance(node, ast.RuleCheckBlock):
        for stmt in reversed(node.body):
            pending.append(("statement", stmt, RULE_BODY_OPERATION))
        pending.append(("value", node.comments, DIRECTIVE_ARGUMENT))
        return
    if isinstance(node, ast.Device):
        for program in reversed(node.programs):
            pending.append(("statement", program, PROPERTY_EXPRESSION))
        if isinstance(node.property_specification, ast.DeviceParameters):
            pending.append(("value", node.property_specification.values, SCALAR_EXPRESSION))
        pending.append(("value", node.annotation_layers, LAYER_EXPRESSION))
        return
    if isinstance(node, ast.PropertyBlock):
        for control in node.controls:
            if isinstance(control, ast.DeviceSelect):
                pending.append(("value", control.layers, LAYER_EXPRESSION))
        for stmt in reversed(node.body):
            pending.append(("statement", stmt, PROPERTY_EXPRESSION))
        return
    if isinstance(node, ast.DMacro):
        for stmt in reversed(node.body):
            pending.append(("statement", stmt, RULE_BODY_OPERATION))
        return
    if isinstance(node, ast.IfDef):
        if isinstance(node, ast.GridDirectionChoice):
            for arm in (node.then_body, node.else_body):
                annotations.grid_shared[id(directional_grid.header(arm))] = node.rows
            pending.extend(("value", row, SCALAR_EXPRESSION) for row in reversed(node.rows))
        for stmt in reversed(node.else_body):
            pending.append(("statement", stmt, context))
        for stmt in reversed(node.then_body):
            pending.append(("statement", stmt, context))
        pending.append(("value", node.value, DIRECTIVE_ARGUMENT))
        return
    if isinstance(node, ast.IfExpr):
        pending.append(("value", node.condition, SCALAR_EXPRESSION))
        for stmt in reversed(node.else_body):
            pending.append(("statement", stmt, context))
        for branch in reversed(node.elseifs):
            if isinstance(branch, tuple) and len(branch) == 2:
                condition, body = branch
                pending.append(("value", condition, SCALAR_EXPRESSION))
                for stmt in reversed(body):
                    pending.append(("statement", stmt, context))
            else:
                pending.append(("value", branch, context))
        for stmt in reversed(node.then_body):
            pending.append(("statement", stmt, context))
        return
    _push_node_field_contexts(pending, node, context)


def _track_scalar_names(annotations, scalar):
    for leaf in scalar.walk():
        if isinstance(leaf, (ast.LayerRef, ast.StringLiteral)):
            name = leaf.name if isinstance(leaf, ast.LayerRef) else leaf.value
            annotations.scalar_bound_names.add(name.upper())


def _push_value_contexts(pending, annotations, value, context):
    if context == "measurement_value":
        annotations.add(value, SCALAR_EXPRESSION)
        fields = measurement_formula.formula_fields(value)
        if fields is not None:
            pending.extend(("value", child, LAYER_EXPRESSION if role == "layer" else role)
                           for child, role in reversed(fields))
            return
        context = SCALAR_EXPRESSION
    if context == "dfm_value":
        if isinstance(value,ast.FuncCall) and value.name == "NIPROPERTY":
            annotations.has_virtual_property_layer = True
        fields = value_fields(value)
        if fields is not None:
            annotations.add(value, PROPERTY_EXPRESSION)
            roles = {"layer": LAYER_EXPRESSION, "literal": LITERAL_STRING, "dfm_value": "dfm_value"}
            pending.extend(("value", child, roles[role]) for child, role in reversed(fields))
            return
        context = LITERAL_STRING if isinstance(value, ast.StringLiteral) else SCALAR_EXPRESSION
    if isinstance(value, ast.DfmPropertyLabel):
        annotations.add(value, LITERAL_STRING)
        return
    if isinstance(value, (ast.EquationName, ast.TraceName)):
        annotations.add(value, context)
        return
    if isinstance(value, (NamedModifier, RawModifier)):
        modifier_context = value.context(context)
        if modifier_context == "scalar":
            modifier_context = SCALAR_EXPRESSION
        elif modifier_context == "literal":
            modifier_context = LITERAL_STRING
        pending.append(("value", value.value, modifier_context))
        return
    if isinstance(value, ast.Expression):
        annotations.add(value, context)
    if isinstance(value, ast.LayerRef):
        return
    if isinstance(value, ast.EdgeDirectedLayer):
        pending.append(("value", value.layer, LAYER_EXPRESSION))
        return
    if isinstance(value, ast.NumberLiteral):
        return
    if isinstance(value, ast.StringLiteral):
        return
    if isinstance(value, ast.VarRef):
        annotations.add(value, context)
        return
    if isinstance(value, ast.BinaryOp):
        if value.op == "STAMP" or value.op in edge_selection.MODES:
            annotations.needs_selection_layer_kinds = True
        left, right = binary_child_contexts(value.op, context, SCALAR_EXPRESSION, LAYER_EXPRESSION)
        pending.append(("value", value.right, right))
        pending.append(("value", value.left, left))
        return
    if isinstance(value, ast.UnaryOp):
        if value.op == "COPY":
            annotations.needs_selection_layer_kinds = True
        if value.op == "PUSH" and isinstance(value.operand, (ast.LayerRef, ast.StringLiteral)):
            layer = value.operand
            annotations.grid_layer_names.add((layer.name if isinstance(layer, ast.LayerRef) else layer.value).upper())
        child_context = unary_child_context(value.op, context, SCALAR_EXPRESSION, LAYER_EXPRESSION)
        pending.append(("value", value.operand, child_context))
        return
    if isinstance(value, ast.FilterProperty):
        annotations.scalar_bound_names.update(bound.value.name.upper() for bound in value.constraints
                                              if isinstance(bound.value, ast.LayerRef))
    if isinstance(value, ast.Constraint):
        pending.append(("value", value.value, SCALAR_EXPRESSION))
        return
    if isinstance(value, ast.DfmLayerDerivation):
        pending.append(("value", value.layer, LAYER_EXPRESSION))
        return
    if isinstance(value, ast.DfmSelectClause):
        pending.extend((("value", value.target, LAYER_EXPRESSION), ("value", value.properties, PROPERTY_EXPRESSION)))
        return
    if isinstance(value, ast.DfmPropertyDefinition):
        pending.extend((("value", value.name, LITERAL_STRING), ("value", value.expression, "dfm_value"),
                        ("value", value.constraints, SCALAR_EXPRESSION), ("value", value.tolerance, SCALAR_EXPRESSION)))
        return
    if isinstance(value, ast.AnalyzeFormula):
        pending.extend((("value",value.expression,"dfm_value"),("value",value.constraints,SCALAR_EXPRESSION)))
        return
    if isinstance(value, ast.DatabaseAnnotation):
        pending.extend((("value",value.name,LITERAL_STRING),("value",value.value,LITERAL_STRING)))
        return
    if isinstance(value, ast.DensityDimensions):
        for field in value.values:
            _track_scalar_names(annotations, field)
        pending.append(("value", value.values, SCALAR_EXPRESSION))
        return
    if isinstance(value, ast.EnclosureSide):
        pending.extend((("value", value.metric, SCALAR_EXPRESSION), ("value", value.spacing, SCALAR_EXPRESSION)))
        return
    if isinstance(value, ast.DefectRadius):
        pending.append(("value", value.value, SCALAR_EXPRESSION))
        return
    if isinstance(value, (ast.GeometryOption, ast.TransitionClause)):
        roles = {"layer": LAYER_EXPRESSION, "scalar": SCALAR_EXPRESSION, "literal": LITERAL_STRING}
        for i in reversed(range(len(value.arguments))):
            child = value.arguments[i]
            role = transition_syntax.role(value.kind,i,child) if isinstance(value,ast.TransitionClause) else option_role(value,i)
            pending.append(("value", child, roles[role]))
        return
    if isinstance(value, ast.SizeRestriction):
        pending.extend((("value", value.step, SCALAR_EXPRESSION), ("value", value.layer, LAYER_EXPRESSION)))
        return
    if isinstance(value, ast.RatioInput):
        pending.extend((("value", value.scale, "measurement_value"), ("value", value.layer, LAYER_EXPRESSION)))
        return
    if isinstance(value, ast.RatioReport):
        pending.extend((("value", value.destination, LITERAL_STRING), ("value", value.fields, context)))
        return
    if isinstance(value, ast.RatioReportLayer):
        if value.maximum is not None:
            _track_scalar_names(annotations, value.maximum)
        pending.extend((("value", value.maximum, SCALAR_EXPRESSION), ("value", value.layer, LAYER_EXPRESSION)))
        return
    if isinstance(value, (ast.VoltageParameters, ast.VoltageLayer, ast.VoltageOption)):
        if isinstance(value, ast.VoltageOption) and value.kind == "MAXIMUM" and value.arguments:
            _track_scalar_names(annotations, value.arguments[0])
        roles = {"layer": LAYER_EXPRESSION, "scalar": SCALAR_EXPRESSION, "literal": LITERAL_STRING}
        for child, role in voltage_children(value):
            pending.append(("value", child, roles[role]))
        return
    if isinstance(value, ast.CellFilter):
        roles = {"layer": LAYER_EXPRESSION, "scalar": SCALAR_EXPRESSION, "literal": LITERAL_STRING}
        for index, argument in enumerate(value.arguments):
            pending.append(("value", argument, roles[argument_role(value.kind, index)]))
        return
    if isinstance(value, ast.ConstrainedExpr):
        for modifier in reversed(value.modifier_nodes):
            pending.append(("value", modifier, context))
        for constraint in reversed(value.constraints):
            pending.append(("value", constraint, SCALAR_EXPRESSION))
        pending.append(("value", value.expr, context))
        return
    if isinstance(value, ast.DRCOp):
        if value.op == device_layers.OP:
            annotations.has_device_layer = True
            for m in value.modifiers:
                if isinstance(m, ast.PropertyBlock):
                    pending.append(("statement", m, PROPERTY_EXPRESSION))
                elif not isinstance(m, str):
                    pending.append(("value", m, LAYER_EXPRESSION))
            return
        if value.op == "DFM COPY":
            annotations.has_dfm_copy = True
        if value.op == "DFM HISTOGRAM":
            for option in value.modifiers:
                if isinstance(option, ast.GeometryOption) and option.kind == "BINS" and option.arguments:
                    _track_scalar_names(annotations, option.arguments[0])
        if value.op == "DFM OR":
            annotations.has_dfm_or = True
        if value.op in {"SIZE", "DEANGLE", directional_grid.OP}:
            annotations.needs_database_units = True
        if value.op in LENGTH_SELECTIONS:
            annotations.has_length_selection = True
            annotations.needs_selection_layer_kinds = True
        elif (value.op in edge_selection.MODES or value.op in dfm_polygon_edits.OPS
              or value.op in {dfm_edge_geometry.DIRECTION, "DFM COPY", "DFM OR", "ROTATE", rectangle_enclosure.OP,
                              dfm_fill.OP, dfm_space.OP, dfm_or_edge.OP, dfm_partition.OP, dfm_shift.OP}
              or value.op == dfm_rectangles.RECTANGLES
              or value.op == rectangles.FILL and any(f.kind == "INSIDE OF LAYER" for f in value.modifiers)):
            annotations.needs_selection_layer_kinds = True
        if value.op == dfm_property.MERGE:
            annotations.has_property_merge = True
        if value.op in {dfm_property.SINGLETON, dfm_property.NET}:
            annotations.has_virtual_property_layer = True
        if family := _FACT_FAMILIES.get(value.op):
            for role, x in family.fact_fields(value):
                names = annotations.grid_layer_names if role == "layer" else annotations.scalar_bound_names
                for leaf in x.walk():
                    if isinstance(leaf,(ast.LayerRef,ast.StringLiteral)):
                        names.add((leaf.name if isinstance(leaf,ast.LayerRef) else leaf.value).upper())
        if value.op in {"DFM PITCH", "PUSH"}:
            for layer in value.operands:
                if isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
                    annotations.grid_layer_names.add((layer.name if isinstance(layer, ast.LayerRef) else layer.value).upper())
        if value.op in {"OFFGRID", directional_grid.OP, "DFM REDUNDANT VIAS COUNT", "NET AREA", "AND"}:
            if value.op in {"OFFGRID", directional_grid.OP}:
                directional = value.op == directional_grid.OP
                for layer in value.operands if directional else offgrid.layer_fields(value):
                    if isinstance(layer, (ast.LayerRef, ast.StringLiteral)):
                        annotations.grid_layer_names.add((layer.name if isinstance(layer, ast.LayerRef) else layer.value).upper())
                scalars = (directional_grid.scalar_fields(value.modifiers, annotations.grid_shared.get(id(value), ()))
                           if directional else offgrid.scalar_fields(value))
            else:
                scalars = (c.value for c in value.constraints)
            for scalar in scalars:
                _track_scalar_names(annotations, scalar)
        if value.op == "DFM RDB DEF" and value.modifiers and isinstance(value.modifiers[0], ast.RdbDestination):
            roles = {"layer": LAYER_EXPRESSION, "literal": LITERAL_STRING, "scalar": SCALAR_EXPRESSION}
            for clause in value.modifiers[1:]:
                for child, role in def_fields(clause):
                    if role == "scalar":
                        _track_scalar_names(annotations, child)
                    pending.append(("value", child, roles[role]))
            pending.append(("value", value.operands, LAYER_EXPRESSION))
            return
        if value.modifiers and isinstance(value.modifiers[0], (ast.RdbDestination, ast.RdbLayoutChoice)):
            for clause in reversed(value.modifiers[1:]):
                role = SCALAR_EXPRESSION if clause.keywords == ["MAXIMUM"] else LITERAL_STRING
                if role == SCALAR_EXPRESSION:
                    for argument in clause.arguments:
                        _track_scalar_names(annotations, argument)
                pending.append(("value", clause.arguments, role))
            pending.append(("value", value.operands, LAYER_EXPRESSION))
            return
        contract = OPERATION_SCHEMA_REGISTRY.contract_for(value.op)
        modifier_context = SCALAR_EXPRESSION if contract and contract.positive_scalar_groups else context
        for modifier in reversed(value.modifier_nodes):
            if isinstance(modifier.value, ast.BracketExpr) and (value.op in {"DENSITY", "DENSITY CONVOLVE"} or value.op in net_ratio.OPS):
                pending.append(("value", modifier.value, "measurement_value"))
            elif (value.op == "DFM NARAC" and isinstance(modifier, NamedModifier)
                  and modifier.name == "BY" and isinstance(modifier.value, ast.StringLiteral)):
                pending.append(("value", modifier.value, LITERAL_STRING))
            else:
                pending.append(("value", modifier, modifier_context))
        for constraint in reversed(value.constraints):
            pending.append(("value", constraint, SCALAR_EXPRESSION))
        for index, operand in reversed(list(enumerate(value.operands))):
            operand_context = context
            role = OPERATION_SCHEMA_REGISTRY.operand_role(value.op, index, len(value.operands))
            if role == "literal":
                operand_context = LITERAL_STRING
            elif role == "scalar":
                operand_context = SCALAR_EXPRESSION
            elif role == "layer":
                operand_context = LAYER_EXPRESSION
            pending.append(("value", operand, operand_context))
        return
    if isinstance(value, ast.FuncCall):
        for arg in reversed(value.args):
            pending.append(("value", arg, context))
        return
    if isinstance(value, ast.Expression):
        _push_node_field_contexts(pending, value, context)
        return
    if isinstance(value, ast.AstNode):
        _push_statement_contexts(pending, annotations, value, context)
        return
    if isinstance(value, list):
        for item in reversed(value):
            pending.append(("value", item, context))
        return
    if isinstance(value, tuple):
        if len(value) == 2 and isinstance(value[0], str):
            pending.append(("value", as_modifier(value), context))
            return
        for item in reversed(value):
            pending.append(("value", item, context))


def _push_node_field_contexts(pending, node, context):
    for _, child in reversed(list(node.iter_fields(include_position=False))):
        pending.append(("value", child, context))


def _statement_expression_context(context):
    if context == PROPERTY_EXPRESSION:
        return PROPERTY_EXPRESSION
    if context == RULE_BODY_OPERATION:
        return RULE_BODY_OPERATION
    return LAYER_EXPRESSION


_FACT_FAMILIES = {f.OP: f for f in (dfm_analyze, dfm_fill, dfm_space, dfm_wrap, dfm_property, dfm_size, transition_syntax)}
_FACT_FAMILIES[dfm_property.MERGE] = dfm_property
_FACT_FAMILIES[dfm_property.SINGLETON] = dfm_property
_FACT_FAMILIES[dfm_property.NET] = dfm_property
_FACT_FAMILIES[rectangles.FILL] = rectangles
_FACT_FAMILIES[dfm_rectangles.RECTANGLES] = dfm_rectangles
_FACT_FAMILIES[rectangle_enclosure.OP] = rectangle_enclosure
_FACT_FAMILIES.update(dict.fromkeys(directional_sizing.OPS, directional_sizing))
_FACT_FAMILIES["EXTENTS"] = extents
_FACT_FAMILIES.update(dict.fromkeys(layout_extents.OPS,layout_extents))
_FACT_FAMILIES["DFM GROW"] = measurement_table
_FACT_FAMILIES.update(dict.fromkeys(dfm_edge_geometry.OPS, dfm_edge_geometry))
_FACT_FAMILIES.update(dict.fromkeys(dfm_polygon_edits.OPS, dfm_polygon_edits))
_FACT_FAMILIES[dfm_partition.OP] = dfm_partition
_FACT_FAMILIES[dfm_shift.OP] = dfm_shift
_FACT_FAMILIES.update(dict.fromkeys(dfm_geometry.OPS, dfm_geometry))
_FACT_FAMILIES.update(dict.fromkeys(transforms.OPS, transforms))
_FACT_FAMILIES["SIZE"] = sizing
_FACT_FAMILIES.update(dict.fromkeys(width_selection.OPS, width_selection))
_FACT_FAMILIES.update(dict.fromkeys(neighbor.OPS, neighbor))
_FACT_FAMILIES.update(dict.fromkeys(single_layer_selection.OPS, single_layer_selection))
