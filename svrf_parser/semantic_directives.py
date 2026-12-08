"""Directive contract validation rules for semantic validation."""

from __future__ import annotations

import math
import os
import re

from . import ast, results_database
from .command_dictionary import GEOMETRY_TOLERANCES, NAMED_DIRECTIVES, property_name_count
from .scalar_values import constant_number, scoped_lookup
from .semantic_macros import enable_fmacro
from .semantic_lvs_directives import LvsDirectiveValidationMixin
from .semantic_pex_directives import PexDirectiveValidationMixin
from .semantic_directive_contracts import (
    DIRECTIVE_ALLOWED_ARGUMENT_COUNTS as _DIRECTIVE_ALLOWED_ARGUMENT_COUNTS,
    DIRECTIVE_MIN_ARGUMENTS as _DIRECTIVE_MIN_ARGUMENTS,
    DRC_INCREMENTAL_CONNECT_CONTRACT as _DRC_INCREMENTAL_CONNECT_CONTRACT,
    LVS_IGNORE_PORTS_CONTRACT as _LVS_IGNORE_PORTS_CONTRACT,
    LVS_REPORT_OPTION_CONTRACT as _LVS_REPORT_OPTION_CONTRACT,
    LVS_SOFTCHK_CONTRACT as _LVS_SOFTCHK_CONTRACT,
    LVS_SPICE_STRICT_CONTRACT as _LVS_SPICE_STRICT_CONTRACT,
)
from .semantic_symbols import (
    _coerce_argument_number,
    _coerce_argument_text,
    _normalized_directive_tail,
)


class DirectiveValidationMixin(
    LvsDirectiveValidationMixin,
    PexDirectiveValidationMixin,
):
    """Directive-specific validation helpers used by SemanticValidator."""

    @staticmethod
    def _precision_argument(value, scope, integer):
        if isinstance(value, str):
            name = value.removeprefix("${")[:-1] if value.startswith("${") and value.endswith("}") else value.removeprefix("$")
            if name.isascii() and name.isidentifier():
                if scope.knows_variable(name.upper()):
                    return True
                value = os.environ.get(name, "").strip()
            if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", value):
                return False
            value = float(value)
        return isinstance(value, (int, float)) and value > 0 and (
            isinstance(value, int) or math.isfinite(value) and (not integer or value.is_integer()))

    def _normalized_argument_texts(self, node):
        normalized = []
        for argument in node.arguments:
            text = _coerce_argument_text(argument)
            if text is None:
                return None
            normalized.append(str(text).upper())
        return normalized

    def _matches_numeric_argument(
        self,
        argument,
        scope,
        *,
        positive=False,
        non_negative=False,
        integer=False,
    ):
        numeric = _coerce_argument_number(argument)
        if numeric is not None:
            if positive and numeric <= 0:
                return False
            if non_negative and numeric < 0:
                return False
            if integer and isinstance(numeric, float) and not numeric.is_integer():
                return False
            return True
        text = _coerce_argument_text(argument)
        return self._matches_numeric_text(
            text,
            scope,
            positive=positive,
            non_negative=non_negative,
            integer=integer,
        )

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


    def _validate_directive_arguments(self, node, scope):
        keyword_tuple = tuple(node.keywords)
        args = node.arguments
        if domain := GEOMETRY_TOLERANCES.get(keyword_tuple):
            if len(args) == 1:
                x = constant_number(args[0], lookup=scoped_lookup(self.scalar_values, scope, self.symbol_table.guards),
                                    on_error=self.error)
                if x is not None and (x < 0 or domain == "angle" and x > 180):
                    self.error("semantic.drc_tolerance."+domain,
                               "Expected an angle from 0 to 180 degrees" if domain == "angle" else "Expected a nonnegative distance",
                               args[0])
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

        if keyword_tuple == ("PRECISION",):
            if len(args) in (1, 2) and not all(self._precision_argument(a, scope, len(args) == 2) for a in args):
                self.error("semantic.directive.invalid_value", "PRECISION requires a positive number or two positive integers", node)
            return
        if keyword_tuple == ("RESOLUTION",):
            if len(args) not in (1, 2) or not all(self._matches_numeric_argument(a, scope, positive=True, integer=True) for a in args):
                self.error("semantic.directive.invalid_value", "RESOLUTION expects one or two positive grid integers", node)
            return

        if keyword_tuple == ("POLYGON",):
            if len(args) < 5 or len(args) % 2 == 0:
                self.error("semantic.directive.polygon_coordinates",
                           "POLYGON requires at least two coordinate pairs followed by a layer", node)
            elif len(args) == 5 and all(isinstance(a, (int, float)) for a in args[:4]):
                if args[0] >= args[2] or args[1] >= args[3]:
                    self.error("semantic.directive.polygon_rectangle",
                               "Rectangle coordinates must give the lower-left then upper-right corner", node)
            return
        if keyword_tuple == ("SNAP", "OFFGRID"):
            if args not in (["YES"], ["NO"]):
                self.error("semantic.directive.invalid_value", "SNAP OFFGRID expects YES or NO", node)
            return
        if keyword_tuple == ("LAYER", "RESOLUTION"):
            grid_start = len(args)
            while (grid_start > 0 and not isinstance(args[grid_start - 1], ast.Expression)
                   and self._matches_numeric_argument(args[grid_start - 1], scope, positive=True, integer=True)):
                grid_start -= 1
            if not (grid_start >= 1 and len(args) - grid_start in (1, 2)
                    and all(isinstance(a, str) for a in args[:grid_start])):
                self.error("semantic.directive.argument_shape",
                           "LAYER RESOLUTION expects layer names followed by one or two positive grid integers", node)
            else:
                for name in args[:grid_start]:
                    self._warn_unknown_layer("semantic.layer_resolution.unknown_layer", name, node, scope)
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
            if normalized is None:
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

        if keyword_tuple == ("LVS", "SOFTCHK"):
            normalized = self._normalized_argument_texts(node)
            if normalized is None:
                return
            if (
                len(normalized) >= 2
                and normalized[1] not in _LVS_SOFTCHK_CONTRACT.value_sets["second_arg_values"]
            ):
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS SOFTCHK expects LOWER, CONTACT, or UPPER as the optional second argument",
                    node,
                )
                return
            if (
                len(normalized) == 3
                and normalized[2] not in _LVS_SOFTCHK_CONTRACT.value_sets["third_arg_values"]
            ):
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS SOFTCHK only allows ALL as the optional third argument",
                    node,
                )
            return

        if keyword_tuple == ("LVS", "SPICE", "STRICT"):
            normalized = self._normalized_argument_texts(node)
            if normalized is None:
                return
            strict_contract = _LVS_SPICE_STRICT_CONTRACT
            if normalized and normalized[0] not in strict_contract.value_sets["fields"]:
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS SPICE STRICT expects WL as its first argument",
                    node,
                )
                return
            if len(normalized) >= 2 and normalized[1] not in strict_contract.value_sets["values"]:
                self.error(
                    "semantic.directive.invalid_value",
                    "LVS SPICE STRICT expects NO, YES, or NONE as its second argument",
                    node,
                )
            return

        if keyword_tuple == ("DRC", "INCREMENTAL", "CONNECT"):
            normalized = self._normalized_argument_texts(node)
            if normalized is None:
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

        if keyword_tuple == ("DRC", "RESULTS", "DATABASE", "PRECISION"):
            results_database.validate_precision(self, node, scope)
            return

        if keyword_tuple == ("DRC", "MAGNIFY", "DENSITY") or keyword_tuple == ("DRC", "MAGNIFY", "NAR"):
            if node.arguments and not self._matches_numeric_argument(node.arguments[0], scope, positive=True):
                self.error(
                    "semantic.directive.invalid_value",
                    f"{' '.join(node.keywords)} expects a positive numeric value or numeric variable",
                    node,
                )
            return

        if keyword_tuple == ("PEX", "NETLIST"):
            self._validate_pex_netlist_arguments(node, scope)
            return

        if keyword_tuple == ("PEX", "REPORT"):
            self._validate_pex_report_arguments(node, scope)
            return
