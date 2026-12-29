"""Directive contract validation rules for semantic validation."""

from __future__ import annotations

import math

from . import ast, drc_tolerance
from .command_dictionary import GEOMETRY_TOLERANCES, NAMED_DIRECTIVES, PRECISION_HEADS, property_name_count
from .database_units import precision_scale
from .scalar_values import scoped_lookup
from .semantic_macros import enable_fmacro
from .semantic_lvs_directives import LvsDirectiveValidationMixin
from .semantic_directive_contracts import (
    DIRECTIVE_ALLOWED_ARGUMENT_COUNTS as _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS,
    DIRECTIVE_MIN_ARGUMENTS as _DIRECTIVE_MIN_ARGUMENTS,
    DRC_INCREMENTAL_CONNECT_CONTRACT as _DRC_INCREMENTAL_CONNECT_CONTRACT,
    LVS_IGNORE_PORTS_CONTRACT as _LVS_IGNORE_PORTS_CONTRACT,
    LVS_REPORT_OPTION_CONTRACT as _LVS_REPORT_OPTION_CONTRACT,
)
from .semantic_symbols import (
    _coerce_argument_text,
    _normalized_directive_tail,
)


class DirectiveValidationMixin(LvsDirectiveValidationMixin):
    """Directive-specific validation helpers used by SemanticValidator."""

    def _normalized_argument_texts(self, node):
        normalized = []
        for argument in node.arguments:
            text = _coerce_argument_text(argument)
            if text is None:
                return None
            normalized.append(str(text).upper())
        return normalized

    def _matches_numeric_text(
        self,
        text,
        scope,
        *,
        positive=False,
        non_negative=False,
        integer=False,
    ):
        if text is None or text == "":
            return False
        try:
            numeric = float(text)
        except (TypeError, ValueError):
            return scope.knows_variable(str(text).upper())
        if positive and numeric <= 0:
            return False
        if non_negative and numeric < 0:
            return False
        if integer and not numeric.is_integer():
            return False
        return True


    def _validate_boolean_suffix_arguments(self, node, prefix, allowed_values, description):
        normalized = self._normalized_argument_texts(node)
        if normalized is None:
            return
        if len(normalized) < len(prefix):
            return
        if tuple(normalized[: len(prefix)]) != prefix:
            return
        if len(normalized) != len(prefix) + 1:
            self.error(
                "semantic.directive.argument_shape",
                f"{description} expects exactly one trailing value",
                node,
            )
            return
        if normalized[-1] not in allowed_values:
            allowed = ", ".join(sorted(allowed_values))
            self.error(
                "semantic.directive.invalid_value",
                f"{description} expects one of: {allowed}",
                node,
            )

    def _validate_resistance_body(self, node, model):
        args = node.arguments
        device_seed = model == "DEVICE_SEED"
        if len(args) < (2 if device_seed else 1):
            return  # The dictionary reports missing operands.
        tail = args[-1]
        if (len(args) < 2 or not isinstance(tail, ast.OperationClause) or not tail.text.startswith("[")
                or any(isinstance(arg, ast.OperationClause) for arg in args[:-1])):
            self.error("semantic.directive.argument_shape", "Expected one bracketed resistance model", node)
            return
        fields = tail.text[1:-1].replace("[", " [ ").replace("]", " ] ").split()
        if not fields:
            self.error("semantic.directive.argument_shape", "Empty resistance model", tail)
            return
        # PEX NETLIST and PEX EXTRACT TEMPERATURE show flat and nested TC1/TC2.
        values = []
        brackets = []
        tokens = iter(fields)
        for field in tokens:
            if field in ("[", "]"):
                brackets.append((field, len(values)))
                continue
            if field in ("+", "-"):
                field += next(tokens, "")
            try:
                values.append(float(field))
            except ValueError:
                return  # Preserve opaque expression forms.
        extended = model == "SHEET" and len(values) == 4
        if ((not extended and len(values) not in (1, 2))
                or brackets and (not extended or brackets != [("[", 2), ("]", 4)])):
            self.error("semantic.directive.argument_shape", "Invalid resistance coefficient list", tail)
        elif (any(not math.isfinite(value) for value in values) or any(value < 0 for value in values[:2])
              or device_seed and len(values) == 2 and values[1] != 0):
            self.error("semantic.directive.invalid_value", "Invalid resistance coefficients", tail)

    def _validate_directive_arguments(self, node, scope):
        keyword_tuple = tuple(node.keywords)
        args = node.arguments
        if keyword_tuple == ("TITLE",) and len(args) == 1:
            self.single_settings[id(node)] = "TITLE"
            return
        if keyword_tuple in {("RESISTANCE", "RHO"), ("RESISTANCE", "SHEET"), ("RESISTANCE", "DEVICE_SEED")}:
            self._validate_resistance_body(node, keyword_tuple[1])
            return
        if keyword_tuple in {("DFM", "FUNCTION"), ("RESISTANCE", "CONNECTION")}:
            if len(args) < _DIRECTIVE_MIN_ARGUMENTS[keyword_tuple]:
                return
            tail = args[-1]
            if (not isinstance(tail, ast.OperationClause) or not tail.text.startswith("[")
                    or not tail.text[1:-1].strip() or (keyword_tuple == ("DFM", "FUNCTION") and len(args) != 1)):
                self.error("semantic.directive.argument_shape", "Expected a nonempty bracketed body", node)
            return
        if domain := GEOMETRY_TOLERANCES.get(keyword_tuple):
            drc_tolerance.validate(self, node, scope, domain)
            return
        named = NAMED_DIRECTIVES.get(" ".join(keyword_tuple))
        if named:
            if named == "property":
                count = property_name_count(args)
                if len(args) < count:
                    self.error("semantic.directive.missing_argument", "SVRF PROPERTY needs an SVRF name and an OASIS name", node)
                elif any(not isinstance(a, str) or not a for a in (args[0], args[count-1])):
                    self.error("semantic.directive.invalid_value", "Property names cannot be empty", node)
            elif any(not isinstance(a, str) or not a or type(a) is str and "*" in a for a in args):
                self.error("semantic.directive.invalid_value", "Cell names must be nonempty and wildcard names must be quoted", node)
            elif named == "cell_text" and (len(args) > 3 or len(args) >= 2 and type(args[1]) is str and args[1] == "LVS_SUPPLY"
                                          or len(args) == 3 and not (type(args[2]) is str and args[2] == "LVS_SUPPLY")):
                self.error("semantic.directive.argument_shape", "LVS_SUPPLY may follow a target cell or PRIMARY", node)
            return

        if keyword_tuple == ("#UNDEFINE",):
            if len(args) != 1 or not isinstance(args[0], str) or args[0] in {"", "$"}:
                self.error("semantic.preprocessor.undefine_name", "#UNDEFINE expects one control variable name", node)
            return

        if keyword_tuple in PRECISION_HEADS:
            if len(args) in (1, 2):
                guards = self.symbol_table.guards
                numeric = scoped_lookup(self.scalar_values, scope, guards)
                nonscalar = scoped_lookup(self.depth_shapes, scope, guards)
                scale = precision_scale(args, scope.knows_variable, lambda ref: 0 if nonscalar(ref) else numeric(ref),
                                        environment=keyword_tuple == ("PRECISION",))
                if scale == 0:
                    self.error("semantic.directive.invalid_value", "Expected a positive number or two positive integers", node)
                else:
                    self.single_settings[id(node)] = " ".join(keyword_tuple)
            return
        if keyword_tuple == ("SNAP", "OFFGRID"):
            if args not in (["YES"], ["NO"]):
                self.error("semantic.directive.invalid_value", "SNAP OFFGRID expects YES or NO", node)
            return
        if keyword_tuple[:1] == ("#PRAGMA",):
            if (keyword_tuple not in {("#PRAGMA", "ENV"), ("#PRAGMA", "DEFENV")}
                    or len(args) != 2 or not args[0] or "$" in args[1]):
                self.error("semantic.preprocessor.pragma_arguments",
                           "#PRAGMA ENV/DEFENV expects a variable name and a literal default value", node)
            return
        if keyword_tuple[:1] == ("#USING",):
            options = {"ENV": ["LAYOUT", "PLACE", "CELL"], "KEYWORD": ["FMACRO"], "REGEXP": ["GROUP"]}
            if len(keyword_tuple) != 2 or options.get(keyword_tuple[-1]) != args:
                self.error("semantic.preprocessor.using_arguments", "Unrecognized #USING option or arguments", node)
            elif keyword_tuple == ("#USING", "KEYWORD"):
                enable_fmacro(self, node, scope.branch_path)
            return

        if keyword_tuple == ("LVS", "COMPARE", "CASE"):
            self._validate_lvs_compare_case_arguments(node)
            return

        if keyword_tuple[:3] == ("LVS", "RECOGNIZE", "GATES"):
            normalized = _normalized_directive_tail(node, 3)
            if normalized and normalized[0] == "TOLERANCE":
                self._validate_lvs_recognize_gates_tolerance_arguments(node, scope)
                return
            self._validate_lvs_recognize_gates_arguments(node)
            return

        if keyword_tuple == ("LVS", "IGNORE", "PORTS"):
            normalized = self._normalized_argument_texts(node)
            if not normalized:
                return
            if (
                len(normalized) != 1
                or normalized[0] not in _LVS_IGNORE_PORTS_CONTRACT.value_sets["values"]
            ):
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS IGNORE PORTS expects YES or NO",
                    node,
                )
            return

        if keyword_tuple == ("LVS", "REPORT", "OPTION", "NONE"):
            if node.arguments:
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS REPORT OPTION NONE cannot be combined with other options",
                    node,
                )
            return

        if keyword_tuple == ("LVS", "REPORT", "OPTION"):
            normalized = self._normalized_argument_texts(node)
            if normalized is None:
                return
            exclusive_options = _LVS_REPORT_OPTION_CONTRACT.value_sets["exclusive_options"]
            if len(normalized) == 1 and normalized[0] in exclusive_options:
                return
            if any(option in exclusive_options for option in normalized):
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS REPORT OPTION NONE cannot be combined with other options",
                    node,
                )
                return
            invalid = [
                text
                for text in normalized
                if text not in _LVS_REPORT_OPTION_CONTRACT.value_sets["options"]
            ]
            if invalid:
                invalid_text = ", ".join(sorted(set(invalid)))
                self.error(
                    "semantic.directive.invalid_value",
                    f"LVS REPORT OPTION contains unknown option(s): {invalid_text}",
                    node,
                )
            return

        if keyword_tuple == ("DRC", "INCREMENTAL", "CONNECT"):
            normalized = self._normalized_argument_texts(node)
            if not normalized:
                return
            if (
                len(normalized) != 2
                or tuple(normalized[:1])
                != _DRC_INCREMENTAL_CONNECT_CONTRACT.clause_sequences["warning_prefix"][0]
            ):
                self.error(
                    "semantic.directive.invalid_value",
                    "DRC INCREMENTAL CONNECT expects YES/NO or WARNING ENABLE/DISABLE",
                    node,
                )
                return
            if normalized[1] not in _DRC_INCREMENTAL_CONNECT_CONTRACT.value_sets["warning_values"]:
                self.error(
                    "semantic.directive.invalid_value",
                    "DRC INCREMENTAL CONNECT WARNING expects ENABLE or DISABLE",
                    node,
                )
            return
