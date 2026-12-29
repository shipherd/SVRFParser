"""Semantic validation for reconstructed SVRF ASTs."""

from __future__ import annotations

from . import ast, density, device_layers, dfm_fill, rule_groups, string_name_variables, text_selection, via_redundancy
from .configuration_index import ConfigurationIndex
from .database_units import DatabaseUnits
from .layout_cell_lists import CellLists
from .layout_edits import LayoutEdits
from .layout_preservation import Declarations
from .litho import LithoFiles
from .macro_arguments import NumericCalls, check_arguments
from . import drc_tolerance, layout_net_list, perc_pattern, result_configuration, typed_directives
from .diagnostics import SEVERITY_ERROR, SEVERITY_WARNING
from .expression_contexts import annotate_expression_contexts
from .semantic_directives import DirectiveValidationMixin
from .semantic_connectivity import validate_connectivity
from .semantic_derivations import AssignmentCycles
from .semantic_pex_thickness import finish_thickness
from .semantic_original_layers import check_alias_cycles, check_original_layers
from .preprocessor_guards import GuardIndex, configuration_rows, coverage
from .semantic_rdb_layout import LayoutOutputs
from .semantic_node_dispatch import validate_semantic_node
from .semantic_macros import check_fmacro_enablement, check_macro_call, check_macro_cycles
from .semantic_symbols import (
    SymbolTable,
    ValidationScope,
    _node_diagnostic,
    _normalized_scope_name,
    _should_skip_expression_reference,
    _should_skip_symbol_name,
    build_symbol_table,
)
from .semantic_value_validation import ValueValidationMixin
from .symbol_availability import Availability
from .lvs_consistency import ComparisonRules
from . import filter_context, lvs_box, lvs_pin_checks, lvs_pin_controls


class SemanticValidator(DirectiveValidationMixin, ValueValidationMixin):
    """Conservative semantic checks over the parsed AST."""

    def __init__(self, filename="<input>", strict=False, symbol_table=None, expression_contexts=None):
        self.filename = filename
        self.strict = strict
        self.symbol_table = symbol_table or SymbolTable()
        self.expression_contexts = expression_contexts
        self.diagnostics = []
        self.needs_connectivity = False
        self.tracks_connect_inputs = False
        self.has_composite = self.has_extraction = self.has_assignment = False
        self.ascii_outputs = {}
        self.layout_outputs = LayoutOutputs()
        self.def_settings = {}
        self.macro_calls = {}
        self.numeric_calls = NumericCalls() if expression_contexts is None or expression_contexts.has_macro_numbers else None
        self.density_calls = []
        self.litho = LithoFiles()
        self.layer_alias_edges = {}
        self.assignment_cycles = AssignmentCycles()
        self.fmacro_calls = []
        self.fmacro_enable_paths = []
        self.thickness = []
        self.via_specs = []
        self.fill_specs = {}
        self.fill_uses = []
        self.fill_shapes = {}
        self.stack_shapes = []
        self.scalar_values = {}
        self.depth_shapes = {}
        self.output_numbers = {}
        self.grid_layer_kinds = {}
        self.selection_layer_kinds = {}
        self.dfm_or_sources = {}
        self.polygon_facts = {}
        self.preservation = None
        self.database_units = None
        self.layout_place_paths = set()
        self.cell_lists = CellLists()
        self._layout_net_lists = []
        self.typed_families = set()
        self.single_settings = {}
        self.tolerance_uses = set()
        self.has_perc_pattern = False
        self.layout_edits = LayoutEdits()
        self.group_regex_paths = set()
        self.group_regex_uses = []
        self.text_depths = []
        self.layer_origin_uses = []
        self.annotated_devices = {}
        self.device_push = {}
        self.comparison_rules = None

    def error(self, code, message, node, metadata=None):
        self.diagnostics.append(
            _node_diagnostic(SEVERITY_ERROR, code, message, node, self.filename, metadata=metadata)
        )

    def warning(self, code, message, node, metadata=None):
        severity = SEVERITY_ERROR if self.strict else SEVERITY_WARNING
        self.diagnostics.append(
            _node_diagnostic(severity, code, message, node, self.filename, metadata=metadata)
        )

    def validate(self, program):
        statements = program.statements
        if self.symbol_table.guards is None:
            self.symbol_table.guards = GuardIndex(statements)
        with ConfigurationIndex(statements, self.symbol_table.guards) as configuration:
            self._prepare_configuration(configuration)
            scope = ValidationScope.from_symbol_table(self.symbol_table)
            self._validate_statement_list(statements, scope)
            self._check_configuration(configuration)
            self._finish_directives(configuration)
        self._finish_layout(statements)
        self._finish_geometry(statements, closed=True)
        self._finish_macros(statements)
        if self.numeric_calls:
            self.numeric_calls.finish(self, statements)
        check_alias_cycles(self)
        self.assignment_cycles.finish(self)
        return self.diagnostics

    def _prepare_configuration(self, statements):
        """Collect settings needed while visiting individual statements."""
        if not self.expression_contexts or self.expression_contexts.has_lvs_devices:
            self.comparison_rules = ComparisonRules(statements, self.symbol_table.guards)
        if self.expression_contexts and self.expression_contexts.needs_database_units:
            self.database_units = DatabaseUnits(statements, self.symbol_table.guards)
        if self.expression_contexts and self.expression_contexts.has_preservation:
            self.preservation = Declarations(statements, self.symbol_table.guards)

    def _check_configuration(self, statements):
        """Check document-wide settings after recording scoped references."""
        if self.preservation:
            self.preservation.check_settings(self)
        if self.comparison_rules is not None:
            filter_context.check(self, statements)
            lvs_pin_checks.check(self, statements)
        if not self.expression_contexts or self.expression_contexts.has_lvs_pin_swaps:
            lvs_pin_controls.check_swaps(self, statements)
        if not self.expression_contexts or self.expression_contexts.has_hcells:
            lvs_box.check_hcells(self, statements)
        if self.expression_contexts and self.expression_contexts.has_result_controls:
            result_configuration.finish(self, statements)
        if self.expression_contexts:
            names = self.expression_contexts.top_cell_names | self.expression_contexts.virtual_net_names
            if names:
                string_name_variables.validate(self, statements, names)

    def _finish_directives(self, statements):
        self._check_single_settings(statements)
        drc_tolerance.finish(self, statements)
        typed_directives.finish(self, statements)
        if self.has_perc_pattern:
            perc_pattern.finish(self, statements)

    def _finish_layout(self, statements):
        self.cell_lists.finish(self)
        if self._layout_net_lists:
            layout_net_list.finish(self)
        self.layout_edits.finish(self)
        device_layers.check_push(self)
        rule_groups.finish(self, statements)

    def _finish_geometry(self, statements, *, closed):
        via_redundancy.finish(self)
        dfm_fill.finish(self)
        finish_thickness(self, statements)
        check_original_layers(self, statements)
        text_selection.finish(self, statements)
        self._check_connectivity(statements, closed)

    def _finish_macros(self, statements):
        check_fmacro_enablement(self)
        self.litho.finish(self)
        density.finish_macro_fields(self, statements)
        check_macro_cycles(self)

    def _check_single_settings(self, statements):
        if len(self.single_settings) < 2:
            return
        seen = {}
        for node, region, certain in configuration_rows(statements, self.symbol_table.guards):
            if not certain or (name := self.single_settings.get(id(node))) is None:
                continue
            previous = seen.setdefault(name, set())
            level = coverage(previous, region)
            if level:
                report = self.error if level == 2 else self.warning
                code = "semantic.results.duplicate" if name == "DRC RESULTS DATABASE PRECISION" else "semantic.directive.duplicate"
                report(code, name + " may be specified only once", node)
            previous.add(region)

    def _check_connectivity(self, statements, closed):
        sets = self.has_composite and self.has_extraction
        derivations = self.has_assignment and self.has_extraction
        if self.needs_connectivity or sets or derivations:
            validate_connectivity(self, statements, guards=self.symbol_table.guards, closed=closed,
                                  track_inputs=self.tracks_connect_inputs, track_sets=sets, track_derivations=derivations)

    def _warn_unknown_layer(self, code, name, node, scope, *, named=False):
        if scope.knows_layer_like(name):
            return
        if self._warn_conditional_symbol(("layers",), name, node, scope):
            return
        if self._warn_local_only(name, node, "layer"):
            return
        # Defer external spellings only after checking actual declarations.
        if not named and _should_skip_symbol_name(name):
            return
        self.warning(code, f"Unknown layer reference {name}", node, metadata={"symbol": name})

    def _warn_local_only(self, name, node, context):
        if _normalized_scope_name(name) not in self.symbol_table.local_only_references:
            return False
        self.warning("semantic.reference.local_scope_only",
                     f"Reference {name} is only defined in local rule, macro, or property scopes elsewhere in this file",
                     node, metadata={"symbol": name, "reference_context": context})
        return True

    def _validate_local_svrf(self, node, outer):
        table, diagnostics = build_symbol_table(node.body, self.filename, self.strict)
        self.diagnostics.extend(diagnostics)
        scope = ValidationScope.from_symbol_table(table)
        while outer is not None:
            scope.variables.update(outer.variables)
            scope.conditional.setdefault("variables", set()).update(outer.conditional.get("variables", ()))
            outer = outer.parent
        names = {_normalized_scope_name(key) for key, _ in node.variables}
        if (scope.variables & (names | set(table.variables)) or names & set(table.variables)
                or len(names) != len(node.variables)):
            self.error("semantic.dfm.local_variable", "Conflicting local SVRF variable declarations", node)
        for key in names:
            scope.define_variable(key)
        for name, _ in node.inputs:
            scope.define_layer(name)
        for name in node.outputs:
            if not table.knows_layer_like(name):
                self.error("semantic.dfm.local_output", f"Local SVRF output {name} is not defined by the body", node)
        program = ast.Program(statements=node.body)
        nested = type(self)(self.filename, self.strict, table, annotate_expression_contexts(program))
        nested.database_units = self.database_units
        nested.preservation = self.preservation
        with ConfigurationIndex(node.body, table.guards) as configuration:
            if nested.expression_contexts.has_lvs_devices:
                nested.comparison_rules = ComparisonRules(configuration, table.guards)
            nested._validate_statement_list(node.body, scope)
            nested._finish_directives(configuration)
        # Local programs have their own layout and cycle diagnostic order.
        nested.layout_edits.finish(nested)
        if nested._layout_net_lists:
            layout_net_list.finish(nested)
        device_layers.check_push(nested)
        nested._finish_geometry(node.body, closed=False)
        nested._finish_macros(node.body)
        nested.assignment_cycles.finish(nested)
        if nested.numeric_calls:
            nested.numeric_calls.finish(nested, node.body)
        self.diagnostics.extend(nested.diagnostics)

    def _warn_conditional_symbol(self, kinds, name, node, scope, context="generic"):
        status = scope.availability(kinds, name)
        if status == Availability.ABSENT and self.symbol_table is not None:
            status = self.symbol_table.availability(kinds, name, scope.branch_path)
        if status not in {Availability.CONDITIONAL, Availability.UNAVAILABLE}:
            return False
        message = (f"Reference {name} is only defined in some conditional branches"
                   if status == Availability.CONDITIONAL
                   else f"Reference {name} is only defined in a mutually exclusive branch")
        self.warning(
            f"semantic.reference.{status.value}", message, node,
            metadata={"symbol": name, "availability": status.value, "reference_context": context},
        )
        return True

    def _validate_macro_reference(self, name, node, scope, *, device=False):
        before = len(self.diagnostics)
        dependent = check_arguments(self, node, scope)
        if self.numeric_calls and len(self.diagnostics) == before:
            self.numeric_calls.record(node, name, scope.macro_owner, scope.branch_path, dependent)
        if scope.knows_macro(name):
            check_macro_call(self, name, node, scope, device)
            return
        if self._warn_conditional_symbol(("macros",), name, node, scope):
            check_macro_call(self, name, node, scope, device)
            return
        self.error(
            "semantic.device.undefined_cmacro" if device else "semantic.macro.undefined",
            f"DEVICE references undefined CMACRO {name}" if device
            else f"Macro call references undefined {node.kind} {name}",
            node,
        )

    def _warn_unknown_reference(self, code, name, node, scope, context="generic", quoted=False):
        if not name or context == "literal":
            return
        if self.assignment_cycles.current and context in {"layer", "rule_body_operation"}:
            self.assignment_cycles.reference(name, node, scope)
        if scope.knows_reference(name):
            return
        known = self.symbol_table.knows_reference(name)
        if (not quoted and not known and _should_skip_expression_reference(name)
                and _normalized_scope_name(name) not in self.symbol_table.local_only_references):
            return
        if self._warn_conditional_symbol(("layers", "variables"), name, node, scope, context):
            return
        if self.symbol_table.availability(("variables",), name, scope.branch_path) == Availability.DEFINITE:
            if scope.defer_variable_order:
                return
            self.error(
                "semantic.variable.before_definition",
                f"Variable {name} is used before its VARIABLE declaration",
                node,
                metadata={"symbol": name},
            )
            return
        if self._warn_local_only(name, node, context):
            return
        if context == "scalar":
            self.warning(
                "semantic.reference.scalar_undefined",
                f"Unresolved scalar parameter-like identifier {name}",
                node,
                metadata={"symbol": name, "reference_context": context},
            )
            return
        self.warning(
            code,
            f"Unknown layer or variable reference {name}",
            node,
            metadata={"symbol": name, "reference_context": context},
        )

    def _validate_node(self, node, scope, pending):
        validate_semantic_node(self, node, scope, pending)

    def expression_context_for(self, node, fallback="generic"):
        if self.expression_contexts is None:
            return fallback
        return self.expression_contexts.semantic_context_for(node, fallback)


def validate_semantics(program, filename="<input>", strict=False, symbol_table=None):
    """Return semantic diagnostics for *program*."""

    symbol_diags = []
    if symbol_table is None:
        symbol_table, symbol_diags = build_symbol_table(
            program.statements,
            filename=filename,
            strict=strict,
        )
    expression_contexts = annotate_expression_contexts(program)
    validator = SemanticValidator(
        filename=filename,
        strict=strict,
        symbol_table=symbol_table,
        expression_contexts=expression_contexts,
    )
    return [*symbol_diags, *validator.validate(program)]
