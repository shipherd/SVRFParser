"""Iterative value-validation pass helpers for semantic validation."""

from __future__ import annotations

from . import ast, edge_selection, measurement_formula, transition_syntax
from .property_fields import value_fields
from .dfm_voltage import children as voltage_children
from .geometry_measure import validate_angle
from .measurement_fields import option_role
from .scalar_values import constant_number
from .expression_contexts import binary_child_contexts, unary_child_context
from .modifiers import NamedModifier, RawModifier, as_modifier
from .semantic_symbols import (
    _collect_statement_placeholders,
    _property_function_skipped_arg_indexes,
)

_ITERATIVE_VALUE_NODES = (
    ast.BinaryOp,
    ast.ConstrainedExpr,
    ast.Constraint,
    ast.EncryptedBlock,
    ast.FuncCall,
    ast.NumberLiteral,
    ast.StringLiteral,
    ast.UnaryOp,
)


class ValueValidationMixin:
    """Expression/value traversal helpers used by SemanticValidator."""

    def _run_tasks(self, pending):
        while pending:
            task, payload = pending.pop()
            if task == "node":
                node, scope = payload
                self._validate_node(node, scope, pending)
                continue
            if task == "values":
                values, scope = payload
                self._validate_values(values, scope, pending)
                continue
            if task == "merge_branches":
                scope, branches = payload
                scope.merge_branches(branches)

    def _push_statement_tasks(self, pending, statements, scope):
        for statement in reversed(statements):
            pending.append(("node", (statement, scope)))

    def _validate_statement_list(self, statements, scope):
        pending = []
        self._push_statement_tasks(pending, statements, scope)
        self._run_tasks(pending)

    def _validate_value(self, value, scope, context="generic"):
        values = [(value, context)]
        self._run_tasks([("values", (values, scope))])

    def _validate_values(self, pending, scope, tasks):
        while pending:
            current, current_context = pending.pop()
            if isinstance(current, (NamedModifier, RawModifier)):
                pending.append((current.value, current.context(current_context)))
                continue
            if isinstance(current, ast.AstNode):
                if current_context == "measurement_value":
                    fields = measurement_formula.formula_fields(current)
                    if fields is not None:
                        pending.extend(reversed(fields))
                        continue
                    current_context = "scalar"
                if current_context == "dfm_value":
                    if isinstance(current,ast.DfmFormulaChoice):
                        guards = self.symbol_table.guards
                        for side,arm in ((True,current.then_body),(False,current.else_body)):
                            child = scope.child((id(current),side))
                            if not guards or guards.resolve(child.branch_path) is not None:
                                self._validate_value(arm,child,"dfm_value")
                        continue
                    fields = value_fields(current)
                    if fields is not None:
                        pending.extend(reversed(fields))
                        continue
                    current_context = "literal" if isinstance(current, ast.StringLiteral) else "scalar"
                current_context = self.expression_context_for(current, current_context)
                if isinstance(current, ast.ErrorNode):
                    self.error(
                        "semantic.error_node",
                        current.message or "Recovered parser error",
                        current,
                    )
                    continue
                if isinstance(current, ast.LayerRef):
                    self._warn_unknown_reference(
                        "semantic.reference.undefined",
                        current.name,
                        current,
                        scope,
                        context=current_context,
                    )
                    continue
                if isinstance(current, ast.StringLiteral):
                    tags = self.expression_contexts.get(current) if self.expression_contexts else ()
                    if current_context in {"layer", "rule_body_operation", "scalar"} and "directive_argument" not in tags:
                        self._warn_unknown_reference(
                            "semantic.reference.undefined", current.value, current, scope,
                            context=current_context, quoted=True,
                        )
                    continue
                if isinstance(current, ast.VarRef):
                    if not scope.knows_variable(current.name) and not self._warn_conditional_symbol(
                        ("variables",), current.name, current, scope, context="scalar",
                    ):
                        self.warning(
                            "semantic.varref.undefined",
                            f"Description variable reference ^{current.name} has no matching VARIABLE",
                            current,
                            metadata={"symbol": current.name},
                        )
                    continue
                if isinstance(current, ast.DensityDimensions):
                    pending.append((current.values, "scalar"))
                    continue
                if isinstance(current, ast.EdgeDirectedLayer):
                    pending.append((current.layer, "layer"))
                    continue
                if isinstance(current, ast.GeometryOption):
                    pending.extend((current.arguments[i], option_role(current,i)) for i in reversed(range(len(current.arguments))))
                    continue
                if isinstance(current, ast.EnclosureSide):
                    pending.extend(((current.metric, "scalar"), (current.spacing, "scalar")))
                    continue
                if isinstance(current, ast.TransitionClause):
                    pending.extend((x, transition_syntax.role(current.kind,i,x))
                                   for i,x in reversed(list(enumerate(current.arguments))))
                    continue
                if isinstance(current, ast.DefectRadius):
                    pending.append((current.value, "scalar"))
                    continue
                if isinstance(current, ast.SizeRestriction):
                    pending.extend(((current.step, "scalar"), (current.layer, "layer")))
                    continue
                if isinstance(current, ast.RatioInput):
                    pending.extend(((current.scale, "measurement_value"), (current.layer, "layer")))
                    continue
                if isinstance(current, ast.RatioReport):
                    pending.extend(((current.fields, "generic"), (current.destination, "literal")))
                    continue
                if isinstance(current, ast.RatioReportLayer):
                    pending.extend(((current.maximum, "scalar"), (current.layer, "layer")))
                    continue
                if isinstance(current, ast.DfmLayerDerivation):
                    if scope.macro_owner is not None:
                        self.error("semantic.select.macro_derivation", "Pass a derived layer as a macro argument", current)
                    pending.append((current.layer, "layer"))
                    continue
                if isinstance(current, ast.DfmSelectClause):
                    pending.extend(((current.properties, "generic"), (current.target, "layer")))
                    continue
                if isinstance(current, ast.DfmPropertyDefinition):
                    name = current.name.value
                    if name.startswith("-") and name != "-":
                        self.error("semantic.select.property_name", "Only the discard name may start with -", current.name)
                    tolerance = constant_number(current.tolerance)
                    if tolerance is not None and tolerance < 0:
                        self.error("semantic.select.tolerance", "Absolute tolerance cannot be negative", current.tolerance)
                    pending.extend(((current.tolerance, "scalar"), (current.constraints, "scalar"),
                                    (current.expression, "dfm_value")))
                    continue
                if isinstance(current, ast.AnalyzeFormula):
                    pending.extend(((current.constraints,"scalar"), (current.expression,"dfm_value")))
                    continue
                if isinstance(current, ast.DatabaseAnnotation):
                    continue  # Both values are metadata, not symbol references.
                if isinstance(current, (ast.VoltageLayer, ast.VoltageParameters, ast.VoltageOption)):
                    pending.extend(reversed(list(voltage_children(current))))
                    continue
                if isinstance(current, ast.Constraint):
                    pending.append((current.value, "scalar"))
                    continue
                if isinstance(current, ast.BinaryOp):
                    if current.op in edge_selection.MODES:
                        edge_selection.validate_layers(self, current, scope)
                    if current.op == "STAMP":
                        from .offgrid import selection_layer_kind
                        for x in (current.left,current.right):
                            if selection_layer_kind(self,scope,x) in {"edge","error"}:
                                self.error("semantic.stamp.layer_kind","STAMP requires original layers or derived polygons",x)
                    left, right = binary_child_contexts(current.op, current_context, "scalar", "layer")
                    pending.append((current.right, right))
                    pending.append((current.left, left))
                    continue
                if isinstance(current, ast.UnaryOp):
                    # The layer parser also uses NOT for symbolic ! and compound selectors.
                    if (current_context == "layer" and current.op == "NOT"
                            and isinstance(current.operand, (ast.LayerRef, ast.NumberLiteral, ast.StringLiteral))
                            and (current.source_text or "").lstrip("( \t\r\n")[:3].upper() == "NOT"):
                        self.error("semantic.drc.missing_operand", "NOT requires two layers", current)
                    if current.op == "COPY":
                        from .offgrid import selection_layer_kind
                        if selection_layer_kind(self,scope,current.operand) == "error":
                            self.error("semantic.copy.layer_kind", "COPY requires an original, polygon or edge layer", current.operand)
                    if current.op == "ANGLE":
                        self.error("semantic.angle.constraint", "ANGLE requires an angle constraint", current)
                    if current.op == "PUSH":
                        from .push import validate_input
                        validate_input(self, current.operand, scope)
                    operand_context = unary_child_context(current.op, current_context, "scalar", "layer")
                    pending.append((current.operand, operand_context))
                    continue
                if isinstance(current, ast.ConstrainedExpr):
                    base = current.expr
                    if isinstance(base, ast.BinaryOp) and base.op in edge_selection.COUNT:
                        edge_selection.validate_bounds(self, current.constraints, scope)
                    if isinstance(base, ast.UnaryOp) and base.op == "ANGLE":
                        validate_angle(self, current)
                        base = base.operand
                    for modifier in reversed(current.modifier_nodes):
                        pending.append((modifier, "generic"))
                    for constraint in reversed(current.constraints):
                        pending.append((constraint, "generic"))
                    pending.append((base, current_context))
                    continue
                if isinstance(current, ast.FuncCall):
                    skipped_indexes = set(_property_function_skipped_arg_indexes(current))
                    for idx, arg in reversed(list(enumerate(current.args))):
                        if idx not in skipped_indexes:
                            pending.append((arg, "generic"))
                    continue
                if isinstance(current, _ITERATIVE_VALUE_NODES):
                    children = []
                    for _, child in current.iter_fields(include_position=False):
                        children.append((child, current_context))
                    pending.extend(reversed(children))
                    continue
                # Resume siblings only after the nested operation and its fields.
                if pending:
                    tasks.append(("values", (pending, scope)))
                tasks.append(("node", (current, scope)))
                return
            if isinstance(current, list):
                pending.extend((item, current_context) for item in reversed(current))
                continue
            if isinstance(current, tuple):
                if len(current) == 2 and isinstance(current[0], str):
                    pending.append((as_modifier(current), current_context))
                    continue
                pending.extend((item, current_context) for item in reversed(current))

    def _validate_if_expr(self, node, scope, pending):
        self._validate_value(node.condition, scope)
        bodies = [node.then_body]
        for branch in node.elseifs:
            if isinstance(branch, tuple) and len(branch) == 2:
                condition, body = branch
                self._validate_value(condition, scope)
                bodies.append(body)
            else:
                self._validate_value(branch, scope)
        bodies.append(node.else_body)
        branches = [scope.child() for _ in bodies]
        pending.append(("merge_branches", (scope, branches)))
        for body, branch_scope in reversed(list(zip(bodies, branches))):
            for name in _collect_statement_placeholders(body, include_conditionals=False):
                branch_scope.define_placeholder(name)
            self._push_statement_tasks(pending, body, branch_scope)
