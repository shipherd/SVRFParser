"""DRC operation and operation-expression handlers for the live parser path."""

from __future__ import annotations

from dataclasses import replace

from . import ast
from .command_dictionary import DRAWN_CHECKS, OP_STARTS, match_tokens
from .density import parse_convolve, take_option as take_density_option
from .geometry_measure import align, angle, cog, convex_edge
from . import device_layers, layout_extents, transforms
from . import dfm_edge_geometry, edge_selection
from . import dfm_partition, dfm_polygon_edits, dfm_shift
from . import dfm_circle, dfm_classify, dfm_density, dfm_gca
from . import dfm_jogclean, dfm_or_edge, dfm_polygons, dfm_segment
from . import dfm_shapes, dfm_stripe, dfm_transform
from . import dfm_empty, dfm_extend, dfm_filter, dfm_rectangles, dfm_spec_contour, pattern_controls
from . import dfm_or
from . import dimensional_operands
from . import net_ratio
from .dfm_select import select_secondary
from .dfm_histogram import parse_histogram
from . import array_region, critical_area, dfm_analyze, dfm_copy, dfm_pitch, directional_grid, directional_sizing, extents, offgrid, path_check, via_redundancy, width_selection
from . import dfm_property, dfm_read, dfm_size, dfm_transition, dfm_wrap
from .measurement_table import grow, measurement_table
from .measurement_fields import argument, head, next_field_infix, resume_before_field
from .dfm_voltage import OPS as VOLTAGE_OPS, parse_voltage
from .modifiers import QuotedScalar
from .numeric_expression import FUNCTIONS as NUMERIC_FUNCTIONS
from .exceptions import ParseError
from .operation_expression_handlers import OperationExpressionParserMixin
from .operation_modifier_handlers import OperationModifierParserMixin
from .operation_normalizer import normalize_operation_parts
from .operation_schema import CONNECTIVITY_DEPENDENCY, OPERATION_SCHEMA_REGISTRY
from .rdb import RdbParserMixin
from .sizing import size_steps
from .rectangles import fill as rectangle_fill, rectangle
from . import dfm_fill, dfm_random, dfm_space, rectangle_enclosure
from .svrf_spec import PARSER_SPEC
from .tokens import TokenType

TT = TokenType

# Parsers with the common (parser, location, operation_name) signature.
# The C table generator binds the same strategies to their native handlers.
NAMED_OPERATION_PARSERS = {
    "with_edge": edge_selection.parse_with_edge,
    "dfm_circle": dfm_circle.parse,
    "dfm_classify": dfm_classify.parse,
    "dfm_density": dfm_density.parse,
    "dfm_gca": dfm_gca.parse,
    "dfm_jogclean": dfm_jogclean.parse,
    "dfm_or_edge": dfm_or_edge.parse,
    "dfm_polygons": dfm_polygons.parse,
    "dfm_segment": dfm_segment.parse,
    "dfm_shapes": dfm_shapes.parse,
    "dfm_stripe": dfm_stripe.parse,
    "dfm_transform": dfm_transform.parse,
    "dfm_empty": dfm_empty.parse,
    "dfm_contour": dfm_spec_contour.parse_operation,
    "dfm_partition": dfm_partition.parse,
    "dfm_polygon_edits": dfm_polygon_edits.parse,
    "dfm_shift": dfm_shift.parse,
    "dfm_extend": dfm_extend.parse,
    "dfm_filter": dfm_filter.parse,
    "dfm_rectangles": dfm_rectangles.parse,
    "pattern_controls": pattern_controls.parse,
}

_COMPARISON_SYMBOLS = PARSER_SPEC.table("comparison_symbols")
_DFM_VALUE_READERS = frozenset(
    f"DFM_{kind}_{suffix}"
    for kind in ("NUM", "NUMERIC", "STR", "STRING", "VEC", "VECTOR")
    for suffix in ("VAL", "VALUE")
)


class OperationParserMixin(OperationExpressionParserMixin, OperationModifierParserMixin, RdbParserMixin):
    """SVRF-specific operation handlers used by expression dispatch."""

    def _parse_function_call(self):
        start = self._cur()
        name = self._parse_name()
        self._expect(TT.SYMBOL, "(")
        args = []
        numeric = self._expression_context == "scalar" and name in NUMERIC_FUNCTIONS
        property_call = self._active_statement_cst("property") is not None
        data_reader = property_call and name in _DFM_VALUE_READERS
        self._skip_newlines()
        while not self._at(TT.EOF) and not self._at_symbol(")"):
            if numeric or property_call:
                if args:
                    self._expect(TT.SYMBOL, ",")
                    self._skip_newlines()
                if self._at_symbol(",") or self._at_symbol(")"):
                    token = self._cur()
                    message = "Expected a property function argument" if property_call else "Expected a numeric function argument"
                    raise ParseError(message, token.line, token.col, token)
            elif self._match(TT.SYMBOL, ","):
                continue
            if data_reader and len(args) == 1:
                # A key such as AREA or PERIM is not a prefix operation here.
                i = self.pos
                if self._cur().type not in (TT.IDENT, TT.STRING):
                    self._field_error("Expected a DFM property name")
                key = self._parse_name(preserve_case=True)
                args.append(self._finish_node(ast.DfmPropertyLabel(key), i))
            else:
                arg = yield self._expression_steps(stop_tokens={",", ")"}, stop_on_newline=False)
                args.append(arg)
            self._skip_newlines()
        if data_reader and len(args) not in (2, 3):
            self._field_error("Expected a layer or pin, property name and optional pin")
        self._expect(TT.SYMBOL, ")")
        return ast.FuncCall(name=name, args=args, **self._loc(start))

    def _parse_prefix_boolean(self):
        start = self._expect(TT.IDENT)
        operands = []
        allow_parenthesized_newlines = self._prefix_boolean_allows_parenthesized_newlines()
        head = self._segmenter.previous_non_newline_index(self.pos - 2)
        assignment_col = self.tokens[head - 1].col if head > 0 and self.tokens[head].value == "=" else None
        self._consume_prefix_boolean_newline(start.col, allow_parenthesized_newlines, assignment_col)
        while True:
            if self._cur().type == TT.NEWLINE:
                if self._consume_prefix_boolean_newline(start.col, allow_parenthesized_newlines, assignment_col):
                    continue
                break
            if self._at_statement_boundary("rule", allow_same_line_statement=False):
                break
            if not self._can_start_expression_token():
                break
            if operands and self._cur().type == TT.IDENT and self._cur().value in self._segmenter.config.infix_words:
                break
            if self._current_token_is_spaced_operand_before_paren():
                operand = self._parse_prefix_operand()
            else:
                operand = yield self._expression_steps(50)
            operands.append(operand)
        return self._build_prefix_boolean_result(start, operands)

    def _prefix_boolean_allows_parenthesized_newlines(self):
        prev_idx = self.pos - 2
        while prev_idx >= 0 and self.tokens[prev_idx].type == TT.NEWLINE:
            prev_idx -= 1
        return (
            prev_idx >= 0
            and self.tokens[prev_idx].type == TT.SYMBOL
            and self.tokens[prev_idx].value == "("
        )

    def _consume_prefix_boolean_newline(self, start_col, allow_parenthesized_newlines, assignment_col=None):
        if self._cur().type != TT.NEWLINE:
            return False
        if not allow_parenthesized_newlines and self._peek_after_newlines().value == "(":
            if not self._segmenter.continues_copy_input(self.pos):
                return False
            if assignment_col is not None:
                start_col = assignment_col
        if not self._segmenter.continues_indented_expression_across_newline(
            self.pos,
            start_col,
            allow_parenthesized=allow_parenthesized_newlines,
        ):
            return False
        self.pos = self._next_non_newline_index()
        return True

    def _build_prefix_boolean_result(self, start, operands):
        if not operands:
            return ast.LayerRef(name=start.value, **self._loc(start))
        if len(operands) == 1:
            return ast.UnaryOp(op=start.value, operand=operands[0], **self._loc(start))
        result = operands[0]
        for operand in operands[1:]:
            result = ast.BinaryOp(op=start.value, left=result, right=operand, **self._loc(start))
        return result

    def _expect_compound_layer(self, words):
        self._consume_rhs_newlines()
        if (not self._can_start_expression_token() or self._segmenter.starts_assignment_at(self.pos)
                or self._segmenter.starts_rule_check_at(self.pos, "top")):
            t = self._cur()
            raise ParseError(f"Expected a layer operand in {' '.join(words)}", t.line, t.col, t, recovery_end=self.pos)

    def _parse_compound_binary_prefix(self):
        start = self._cur()
        op_parts = self._consume_expression_head()
        if tuple(op_parts) == ("NOT", "ANGLE"):
            return ast.UnaryOp("NOT", angle(self), **self._loc(start))
        self._expect_compound_layer(op_parts)
        left = self._parse_prefix_operand()
        self._expect_compound_layer(op_parts)
        right = self._parse_prefix_operand()
        return self._finish_edge_binary(op_parts, left, right, self._loc(start))

    def _finish_edge_binary(self, words, left, right, loc):
        i = self._next_non_newline_index(self.pos)
        op = " ".join(words)
        if (op in edge_selection.MODES and head(self, i, {"ENDPOINT"})
                and not next_field_infix(self, i)):
            if edge_selection.MODES[op] != "touch":
                self._field_error(op + " does not take ENDPOINT", i)
            j = self._next_non_newline_index(i + 1)
            if not head(self, j, {"ONLY", "ALSO"}):
                self._field_error("ENDPOINT requires ALSO or ONLY", i)
            self.pos = j + 1
            return ast.DRCOp(op=op, operands=[left, right], modifiers=["ENDPOINT", self.tokens[j].value], **loc)
        return ast.BinaryOp(op=op, left=left, right=right, **loc)

    def _parse_measurement_operation(self):
        head = self.pos
        start = self._expect(TT.IDENT)
        if self._at(TT.SYMBOL, "(") and self._peek().type == TT.SYMBOL and self._peek().value == ")":
            self._advance()
            self._advance()
            expr = ast.FuncCall(name=start.value, args=[], **self._loc(start))
            if self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS:
                self._finish_node(expr, head)
                constraints = self._parse_constraints()
                return ast.ConstrainedExpr(expr=expr, constraints=constraints, modifiers=[], **self._loc(start))
            return expr
        if start.value == "ANGLE":
            return angle(self)
        if self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS:
            constraints = self._parse_constraints()
            operand = self._parse_expression(50)
            expr = ast.UnaryOp(op=start.value, operand=operand, **self._loc(start))
            self._finish_node(expr, head)
            return ast.ConstrainedExpr(expr=expr, constraints=constraints, modifiers=[], **self._loc(start))
        operand = self._parse_expression(50)
        expr = ast.UnaryOp(op=start.value, operand=operand, **self._loc(start))
        if self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS:
            self._finish_node(expr, head)
            constraints = self._parse_constraints()
            return ast.ConstrainedExpr(expr=expr, constraints=constraints, modifiers=[], **self._loc(start))
        return expr

    def _parse_stamp_operation(self):
        begin = self.pos
        start = self._expect(TT.IDENT, "STAMP")
        reserved = {"BY","ABUT","ALSO"}
        resume_before_field(self,1,{"BY"})
        left = argument(self,reserved,"STAMP","a first layer",layer=True,bp=40,keep_next=True)
        i = self._next_non_newline_index()
        if not head(self,i,{"BY"}):
            self._field_error("STAMP requires BY and a second layer",i)
        self.pos = i+1
        right = argument(self,reserved,"STAMP BY","a second layer",layer=True,bp=40,keep_next=True)
        op = self._finish_node(ast.BinaryOp("STAMP",left,right),begin)
        i = self._next_non_newline_index()
        if not head(self,i,{"ABUT"}):
            if head(self,i,{"ALSO","BY"}):
                self._field_error("Expected ABUT ALSO after STAMP",i)
            return op
        j = self._next_non_newline_index(i+1)
        if not head(self,j,{"ALSO"}):
            self._field_error("STAMP ABUT requires ALSO",j)
        self.pos = j+1
        flag = self._finish_node(ast.GeometryOption("ABUT ALSO",[]),i)
        j = self._next_non_newline_index()
        if head(self,j,reserved):
            self._field_error("Unexpected option after STAMP ABUT ALSO",j)
        return ast.ConstrainedExpr(op,[],[flag],**self._loc(start))

    def _parse_generic_operation(self):
        start_idx = self.pos
        schema = self._resolve_operation_schema(start_idx)
        if schema.parse_strategy == "stamp":
            return self._parse_stamp_operation()
        if schema.parse_strategy == "neighbor":
            from . import neighbor
            if neighbor.primary_at(self, start_idx) == start_idx:
                return neighbor.parse(self, start_idx)
        if schema.parse_strategy == "width_selection" and width_selection.primary_at(self, start_idx) is not None:
            return width_selection.parse(self, start_idx)
        start = self._expect(TT.IDENT)
        self.pos = max(self.pos, schema.end_idx)
        op_name = {"INTERNAL": "INT", "EXTERNAL": "EXT", "ENCLOSURE": "ENC"}.get(schema.name, schema.name)
        return self._parse_operation_from_schema(start, op_name, schema)

    def _parse_operation_from_schema(self, start, op_name, schema):
        if op_name == "DENSITY CONVOLVE":
            return parse_convolve(self, self._loc(start))
        if op_name in DRAWN_CHECKS:
            return ast.DRCOp(op_name, **self._loc(start))
        if op_name in dfm_property.OPS:
            return dfm_property.parse(self, self._loc(start), op_name)
        if op_name == dfm_space.OP:
            return dfm_space.parse(self, self._loc(start))
        if op_name == dfm_fill.OP:
            return dfm_fill.parse(self, self._loc(start))
        if op_name == dfm_random.OP:
            return dfm_random.parse_caf(self, self._loc(start))
        if schema.parse_strategy == "rectangle_fill":
            return rectangle_fill(self, self._loc(start))
        if schema.parse_strategy == "rectangle_enclosure":
            return rectangle_enclosure.parse(self, self._loc(start))
        if schema.parse_strategy == "directional_grid":
            return directional_grid.parse(self, self._loc(start))
        if schema.parse_strategy == "offgrid":
            return offgrid.parse(self, self._loc(start))
        if schema.parse_strategy == "rectangle":
            return rectangle(self, op_name, self._loc(start))
        if schema.parse_strategy == "size":
            return size_steps(self, self._loc(start))
        if schema.parse_strategy == "directional_size":
            return directional_sizing.parse(self, self.pos-1)
        if schema.parse_strategy == "extents":
            return extents.parse(self, self.pos-1)
        if schema.parse_strategy == "layout_extent":
            return layout_extents.parse(self, op_name, self._loc(start))
        if schema.parse_strategy == "transform":
            if op_name == "SHIFT":
                return transforms.shift_steps(self, self._loc(start))
            return transforms.parse(self, op_name, self._loc(start))
        if schema.parse_strategy == "dfm_select":
            return select_secondary(self, self._loc(start))
        if schema.parse_strategy == "dfm_histogram":
            return parse_histogram(self, self._loc(start))
        named = NAMED_OPERATION_PARSERS.get(schema.parse_strategy)
        if named is not None:
            return named(self, self._loc(start), op_name)
        if schema.parse_strategy == "pattern_measure":
            from . import pattern_measure
            return pattern_measure.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_copy":
            return dfm_copy.parse(self, self._loc(start))
        if op_name == dfm_or.OP:
            return dfm_or.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_size":
            return dfm_size.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_edge_geometry":
            return dfm_edge_geometry.parse(self, op_name, self._loc(start))
        if schema.parse_strategy == "dfm_pitch":
            return dfm_pitch.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_wrap":
            return dfm_wrap.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_transition":
            return dfm_transition.parse(self,self._loc(start))
        if schema.parse_strategy == "dfm_read":
            return dfm_read.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_text":
            return dfm_read.parse_text(self, self._loc(start))
        if schema.parse_strategy == "array_region":
            return array_region.parse(self, self._loc(start))
        if schema.parse_strategy == "pathchk":
            return path_check.parse(self, self._loc(start))
        if schema.parse_strategy == "via_redundancy":
            return via_redundancy.parse(self, op_name, self._loc(start))
        if schema.parse_strategy == "critical_area":
            return critical_area.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_analyze":
            return dfm_analyze.parse(self, self._loc(start))
        if schema.parse_strategy == "dfm_align":
            return align(self, self._loc(start))
        if schema.parse_strategy == "convex_edge":
            return convex_edge(self, self._loc(start))
        if schema.parse_strategy == "cog":
            return cog(self, self._loc(start))
        if schema.parse_strategy == "dfm_grow":
            return grow(self, self._loc(start))
        if schema.parse_strategy == "measurement_table":
            return measurement_table(self, op_name, self._loc(start))
        if op_name in VOLTAGE_OPS:
            return parse_voltage(self, start, op_name)
        modifier_starters = self._modifier_starters_for_operation(schema)
        strategy_handlers = {
            "dfm_mat": self._parse_dfm_mat_operation,
            "device_layer": self._parse_device_layer_operation,
            "dfm_rdb": self._parse_dfm_rdb_operation,
            "ornet": self._parse_ornet,
            "directional_geometry": self._parse_directional_geometry,
            "positive_scalar_clauses": self._parse_positive_scalar_clauses,
            "pattern_match": self._parse_pattern_match,
            "pattern_import": self._parse_pattern_import,
        }
        handler = strategy_handlers.get(schema.parse_strategy, self._parse_default_operation)
        return handler(start, op_name, schema, modifier_starters)

    def _parse_positive_scalar_clauses(self, start, op_name, schema, modifier_starters):
        contract = OPERATION_SCHEMA_REGISTRY.contract_for(op_name)

        def argument(role, label):
            i = self._next_non_newline_index()
            token = self.tokens[i]
            if (not self._can_start_expression_token(token) or token.type == TT.STRING and role == "scalar"
                    or self._segmenter.starts_assignment_at(i) or self._segmenter.starts_rule_check_at(i, "top")
                    or i != self.pos and self._starts_line_statement_at(i)):
                raise ParseError(f"Expected {label} in {op_name}", token.line, token.col, token, recovery_end=self.pos)
            self.pos = i
            return self._parse_expression(50 if role == "layer" else 35, context=role)

        operands = [argument(role, role) for role in contract.operand_roles]
        modifiers = []
        for group in contract.positive_scalar_groups:
            for j, key in enumerate(group.keys):
                i = self._next_non_newline_index()
                t = self.tokens[i]
                if t.type != TT.IDENT or t.value != key or self._segmenter.starts_assignment_at(i) or self._segmenter.starts_rule_check_at(i, "top"):
                    if j == 0 and (group.optional or group.default_variable):
                        break
                    raise ParseError(f"Expected {key} in {op_name}", t.line, t.col, t, recovery_end=self.pos)
                self.pos = i + 1
                modifiers.append((key, argument("scalar", f"a value for {key}")))
        return ast.DRCOp(op=op_name, operands=operands, modifiers=modifiers, **self._loc(start))

    def _parse_directional_geometry(self, start, op_name, schema=None, modifier_starters=None, *, left=None):
        operands = [left] if left is not None else []
        modifiers = []
        directions = {"IN": "INSIDE", "OUT": "OUTSIDE", "INSIDE": "INSIDE", "OUTSIDE": "OUTSIDE", "EXTEND": "EXTEND"}
        while True:
            i = self._next_non_newline_index(self.pos)
            t = self.tokens[i]
            if i != self.pos and self._starts_line_statement_at(i):
                break
            j = self._next_non_newline_index(i+1) if t.type == TT.IDENT else i
            if t.type == TT.IDENT and t.value in directions and self.tokens[j].value == "BY":
                modifiers.append(directions[t.value])
                self.pos = i = j
                t = self.tokens[i]
            if t.type == TT.IDENT and t.value == "BY":
                value = self._next_non_newline_index(i + 1)
                factor = self.tokens[value].type == TT.IDENT and self.tokens[value].value == "FACTOR"
                if factor:
                    i = value
                    value = self._next_non_newline_index(i + 1)
                if (not self._can_start_expression_token(self.tokens[value])
                        or (value > i + 1 and self._starts_line_statement_at(value))):
                    missing = self.tokens[i]
                    raise ParseError("Expected a distance", missing.line, missing.col, missing, recovery_end=i + 1)
                self.pos = value
                # Scalar context distinguishes 'distance (layer)' from a function call.
                modifiers.append(("BY FACTOR" if factor else "BY", self._parse_expression(35, context="scalar")))
            elif t.type == TT.IDENT and t.value == "CORNER" and self.tokens[j].value == "FILL":
                self.pos = j+1
                modifiers.append("CORNER FILL")
            elif not operands and self._can_start_expression_token(t) and not self._starts_line_statement_at(i):
                self.pos = i
                operands.append(self._parse_expression(35, context="layer"))
            else:
                break
        return ast.DRCOp(op=op_name, operands=operands, modifiers=modifiers, **self._loc(start))

    def _parse_ornet(self, start, op_name, schema, modifier_starters):
        del schema, modifier_starters
        self._consume_rhs_newlines()
        left = yield self._expression_steps(50)
        self._consume_rhs_newlines()
        right = yield self._expression_steps(50, context="layer")
        modifiers = []
        if self._match(TT.IDENT, "BY"):
            if not (self._at(TT.IDENT, "NET") or self._at(TT.IDENT, "SHAPE")):
                self._expect(TT.IDENT, "NET", "ORNET BY requires NET or SHAPE")
            modifiers.append("BY " + self._advance().value)
        return ast.DRCOp(op=op_name, operands=[left, right], modifiers=modifiers, **self._loc(start))

    def _parse_device_layer_operation(self, start, op_name, schema, modifier_starters):
        return device_layers.parse(self, self._loc(start))

    def _parse_dfm_rdb_operation(self, start, op_name, schema, modifier_starters):
        if op_name == "DFM RDB DEF":
            return self._parse_rdb_def(start)
        if op_name == "DFM RDB ASCII":
            return self._parse_rdb_ascii(start)
        if op_name == "DFM RDB":
            return self._parse_rdb(start, op_name)
        del modifier_starters
        modifiers = []
        while True:
            token = self._cur()
            if token.type == TT.NEWLINE:
                if self._consume_operation_continuation_newlines():
                    continue
                break
            if token.type in (TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT):
                break
            if token.type == TT.SYMBOL and token.value in {"}", "]", ")", ","}:
                break
            if self._starts_same_line_statement_at(self.pos, "rule"):
                break
            if token.type == TT.STRING:
                modifiers.append(QuotedScalar(self._advance().value))
                continue
            if token.type == TT.SYMBOL and token.value == "[":
                modifiers.append(self._parse_bracketed_scalar_sequence())
                continue
            if token.type == TT.SYMBOL and token.value == "(" and schema.parenthesized_scalar_modifiers:
                modifiers.append(self._parse_parenthesized_scalar_sequence())
                continue
            modifiers.append(self._parse_scalar_argument())
        return normalize_operation_parts(
            op_name,
            modifiers=modifiers,
            strategy="dfm_rdb",
            location=self._loc(start),
        )

    def _parse_default_operation(self, start, op_name, schema, modifier_starters):
        if op_name == "DFM OPTIMIZE":
            return self._parse_dfm_optimize_operation(start)
        operands = []
        constraints = []
        modifiers = []
        nodal = CONNECTIVITY_DEPENDENCY.get(op_name) == "filter"
        density = op_name == "DENSITY"
        dimensional = op_name in dimensional_operands.OPS
        ratio = op_name if op_name in net_ratio.OPS else None
        if op_name == "NET AREA RATIO":
            modifier_starters = modifier_starters | {"ACCUMULATE"}

        while True:
            allow_measure_all = op_name == "EXT" and len(operands) == 2 and bool(constraints)
            if allow_measure_all and self._take_measure_all(modifiers):
                continue
            if ratio and self._at_ident("DRC"):
                hit = match_tokens(self.tokens, self.pos)
                if hit and hit[0].name == "DRC NAR RDB":
                    break
            if ratio and net_ratio.take_field(self, ratio, modifiers, constraints):
                continue
            if ratio == net_ratio.ACCUMULATE:
                if (len(operands) < 2 and not constraints and not modifiers and self._at(TT.NEWLINE)
                        and net_ratio.resume_accumulate_inputs(self, len(operands))):
                    continue
                if len(operands) >= 2 and self._field_starts_statement(self.pos):
                    break
            if ratio == net_ratio.BASE and not constraints and not modifiers and net_ratio.take_input(self, operands):
                continue
            if density:
                opt = take_density_option(self, allow_macro=bool(operands or constraints))
                if opt is not None:
                    modifiers.append(opt)
                    if isinstance(opt, ast.BracketExpr):
                        # A formula can precede the main constraint or follow the options.
                        continue
                    modifiers.extend(self._parse_operation_modifiers(modifier_starters, density=True))
                    break
                if self._at(TT.NEWLINE) and self._field_definition(self._next_non_newline_index()):
                    break
            if nodal and (constraints or modifiers) and self._take_not_connected(modifiers):
                continue
            token = self._cur()
            if token.type == TT.NEWLINE:
                if dimensional and not modifiers and len(operands) < 2:
                    i = self._next_non_newline_index()
                    if self._can_start_expression_token(self.tokens[i]) and not self._field_starts_statement(i):
                        if constraints and self._segmenter.starts_infix_line(i):
                            break
                        self.pos = i
                        continue
                if op_name in {"CUT", "TOUCH", "INSIDE", "OUTSIDE", "ENCLOSE", "INTERACT", "NOT INTERACT"} and len(operands) < 2:
                    i = self._next_non_newline_index()
                    if self._can_start_expression_token(self.tokens[i]) and not self._starts_line_statement_at(i):
                        self.pos = i
                        continue
                if self._consume_operation_continuation_newlines():
                    continue
                if schema.allow_nonstatement_expression_newline:
                    if self._segmenter.continues_nonstatement_expression_across_newline(self.pos, "top"):
                        self.pos = self._next_non_newline_index()
                        continue
                break
            if token.type in (TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT):
                break
            if op_name == "DFM FILL WRAP" and token.type == TT.IDENT:
                if operands and token.value == "OUTPUT" and self._peek().type == TT.STRING:
                    modifiers.append(self._advance().value)
                    while self._cur().type == TT.STRING:
                        modifiers.append(QuotedScalar(self._advance().value))
                    break
                if self._starts_same_line_statement_at(self.pos, "top"):
                    break
            if constraints or modifiers:
                if (op_name == "NET AREA" and constraints and token.type == TT.IDENT
                        and (token.value in self._segmenter.config.infix_words
                             or self._segmenter.starts_operation_at(self.pos))):
                    break
                if (
                    self._starts_same_line_statement_at(self.pos, "rule")
                    and not (token.type == TT.IDENT and token.value in modifier_starters)
                ):
                    break
            if token.type == TT.SYMBOL and token.value in {"}", "]", ")", ","}:
                break
            if token.type == TT.SYMBOL and token.value in _COMPARISON_SYMBOLS:
                constraints.extend(self._parse_constraints())
                continue
            if (dimensional and not modifiers and len(operands) < 2
                    and token.type == TT.SYMBOL and token.value in {"(", "["}):
                operands.append(dimensional_operands.read(self, dimensional=True))
                continue
            if token.type == TT.SYMBOL and token.value == "[" and schema.bracket_modifier_mode == "expression":
                modifiers.append(self._parse_expression(stop_on_newline=False, context="dfm"))
                continue
            if token.type == TT.SYMBOL and token.value == "(" and schema.parenthesized_scalar_modifiers:
                index = self.pos
                group = self._parse_parenthesized_scalar_sequence()
                if op_name.startswith("DFM DP "):
                    operands.append(self._operation_clause(index, self.pos))
                else:
                    modifiers.append(group)
                continue
            if token.type == TT.IDENT and token.value in modifier_starters:
                # LAYER alone is not a filter here. Keep BY LAYER and a
                # following layer declaration out of the operand check.
                if (dimensional and token.value == "LAYER"
                        and len(operands) < OPERATION_SCHEMA_REGISTRY.contract_for(op_name).min_operands):
                    bound = self.tokens[self._next_non_newline_index(self.pos + 1)]
                    if bound.type == TT.SYMBOL and bound.value in _COMPARISON_SYMBOLS:
                        self._field_error("Quote LAYER when using it as a layer name")
                # A metric may precede the primary distance. Filters such as
                # ABUT and PROJECTING instead own their following comparison.
                if dimensional and not constraints and token.value in {"OPPOSITE", "SQUARE"}:
                    i = self._next_non_newline_index(self.pos + 1)
                    if self.tokens[i].type == TT.SYMBOL and self.tokens[i].value in _COMPARISON_SYMBOLS:
                        modifiers.append(token.value)
                        self.pos = i
                        continue
                modifiers.extend(
                    self._parse_operation_modifiers(
                        modifier_starters,
                        bracket_modifier_mode=schema.bracket_modifier_mode,
                        parenthesized_scalar_modifiers=schema.parenthesized_scalar_modifiers,
                        connectivity_filter=nodal,
                        allow_measure_all=allow_measure_all,
                        density=density,
                        ratio=ratio, ratio_constraints=constraints,
                    )
                )
                break
            operands.append(self._parse_expression(35))

        self._consume_operation_continuation_newlines()
        if self._cur().type == TT.SYMBOL and self._cur().value in _COMPARISON_SYMBOLS:
            constraints.extend(self._parse_constraints())
        self._consume_operation_continuation_newlines()
        if (not modifiers and self._cur().type == TT.IDENT and self._cur().value in modifier_starters
                and not (density and self._field_definition(self.pos))):
            modifiers.extend(
                self._parse_operation_modifiers(
                    modifier_starters,
                    bracket_modifier_mode=schema.bracket_modifier_mode,
                    parenthesized_scalar_modifiers=schema.parenthesized_scalar_modifiers,
                    connectivity_filter=nodal,
                    allow_measure_all=allow_measure_all,
                    density=density,
                    ratio=ratio, ratio_constraints=constraints,
                )
            )

        if ratio == net_ratio.ACCUMULATE and len(operands) == 2 and not modifiers:
            choice = self._accumulate_formula_choice()
            if choice is not None:
                modifiers.append(choice)
                if not constraints and self.tokens[self._next_non_newline_index()].raw in _COMPARISON_SYMBOLS:
                    net_ratio.take_field(self, ratio, modifiers, constraints)

        if dimensional:
            for bound in constraints:
                value = bound.value
                bound.set_span(bound.line, bound.col, value.end_line, value.end_col,
                               bound.start_offset, value.end_offset, self._slice(bound.start_offset, value.end_offset))

        return normalize_operation_parts(
            op_name,
            operands=operands,
            constraints=constraints,
            modifiers=modifiers,
            strategy=schema.parse_strategy or "default",
            location=self._loc(start),
        )

    def _allow_operation_suffix(self, words, i):
        if self._field_definition(i):
            return False
        if self.tokens[i-1].type != TT.NEWLINE or words == ("DFM", "DV"):
            return True
        # These suffixes belong to DFM even when they can start a command.
        if words == ("DFM",) and self.tokens[i].value in {"DP", "RET", "PROPERTY", "RDB"}:
            return True
        return not self._field_starts_statement(i)

    def _resolve_operation_schema(self, start_idx):
        if self.tokens[start_idx].value == "DFM" and self.tokens[start_idx+1].type == TT.NEWLINE:
            second = self._next_non_newline_index(start_idx+1)
            if self._field_definition(second):
                # Even a dictionary keyword can start a new named rule or assignment.
                bare = OPERATION_SCHEMA_REGISTRY.resolve(self.tokens[start_idx:start_idx+1], 0, lambda i: i)
                return replace(bare, end_idx=start_idx+1)
        schema = OPERATION_SCHEMA_REGISTRY.resolve(
            self.tokens,
            start_idx,
            self._segmenter.next_non_newline_index,
            allow_suffix=self._allow_operation_suffix,
        )
        if schema.parse_strategy == "offgrid":
            i = self._next_non_newline_index(start_idx+1)
            if (self.tokens[i].type == TT.IDENT and self.tokens[i].value == "DIRECTIONAL" and
                    self.tokens[i+1].raw not in {":", "::"} and not self._field_definition(i)):
                return replace(schema, name="OFFGRID DIRECTIONAL", words=("OFFGRID", "DIRECTIONAL"),
                               end_idx=i+1, parse_strategy="directional_grid")
            return schema
        if (schema.parse_strategy in NAMED_OPERATION_PARSERS or
                schema.parse_strategy in {"dfm_select", "dfm_property_variant", "array_region", "dfm_edge_geometry"}):
            tail = schema.end_idx - 1
            if (self.tokens[tail-1].type == TT.NEWLINE or
                    schema.parse_strategy in {"dfm_property_variant", "dfm_or_edge"} or schema.name == "DFM SHIFT EDGE") and (
                    self._field_definition(tail) or self.tokens[tail+1].raw in {":", "::"}):
                # The last word may instead start a qualified rule or assignment.
                prefix = self.tokens[start_idx:tail]
                def next_word(i):
                    while i < len(prefix) and prefix[i].type == TT.NEWLINE:
                        i += 1
                    return i
                short = OPERATION_SCHEMA_REGISTRY.resolve(prefix, 0, next_word)
                return replace(short, end_idx=start_idx+short.end_idx)
        if (schema.name in {"DFM ALIGN", "DFM COG", "DFM COPY", "DFM GROW", "DFM MEASURE", "DFM HISTOGRAM", "DFM OR", "DFM PITCH", "DFM SIZE", "DFM WRAP", "DFM READ", "DFM TEXT"}
                and self.tokens[start_idx + 1].type == TT.NEWLINE
                and (self._field_definition(schema.end_idx - 1) or self.tokens[schema.end_idx].raw in {":", "::"})):
            # A new definition is not the second word of a DFM head.
            return replace(schema, name="DFM", words=("DFM",), end_idx=start_idx + 1, parse_strategy="default")
        if schema.parse_strategy == "via_redundancy":
            return schema  # The grammar distinguishes COUNT from a qualified layer name.
        if schema.name in {dfm_or.OP, dfm_shift.OP}:
            i = self._next_non_newline_index(schema.end_idx)
            if not head(self, i, {"EDGE"}):
                return schema  # EDGE::name is a layer, not the longer command.
        if self.tokens[start_idx].value in OP_STARTS:
            hit = match_tokens(self.tokens, start_idx)
            if hit and hit[0].route == "operation" and hit[1] >= schema.end_idx:
                schema = replace(schema, name=hit[0].name, words=tuple(hit[0].name.split()), end_idx=hit[1])
        return schema
