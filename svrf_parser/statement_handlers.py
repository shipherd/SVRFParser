"""Statement parsing handlers for the live parser path."""

from __future__ import annotations

from . import ast, density
from . import layout_inputs, pin_reports, report_warnings, result_limits, result_reporting, results_database, rule_selection
from . import virtual_connect
from . import directional_sizing, extents, layout_cell_lists, layout_exceptions, layout_preservation, layout_windows, neighbor, result_magnification, single_layer_selection, push, width_selection
from .command_dictionary import (GEOMETRY_TOLERANCES, LAYOUT_FORMATS, NAMED_DIRECTIVES, OPENACCESS_FORMATS, PRECISION_HEADS,
                                 PROPERTY_MATCH, STATEMENT_ROUTES, STMT_STARTS, compact_field_part,
                                 dfm_control_suffix, incomplete_tokens, match_tokens, property_name_count)
from .measurement_fields import argument as measure_argument, atom_end, head as field_head, next_field_infix, no_extra_field
from .keywords import _DIRECTIVE_HEADS
from . import device_layers, layout_edits, lvs_devices, lvs_reduce, typed_directives, text_controls
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES
from .modifiers import QuotedScalar
from .rule_groups import closed_string
from .dfm_spec_parser import DfmSpecParserMixin, _DFM_MODES
from .pattern_match import PatternMatchParserMixin
from .pex_thickness import parse_thickness
from .pex_control import parse as parse_xact_control
from .dfm_defaults import matches_defaults
from .database_units import PrecisionArguments
from .dfm_database import parse as parse_database
from . import dfm_random
from .perc_parser import PercParserMixin
from .ratio_clauses import RatioClauseParserMixin
from .statement_schema import STATEMENT_SCHEMA_REGISTRY
from .statement_shape_handlers import StatementShapeParserMixin
from .tokens import TokenType

TT = TokenType
NO_UNIT_DISPATCH = object()
_OUTPUT_CONTROLS = {" ".join(k) for k in layout_exceptions.HEADS | result_magnification.HEADS | results_database.HEADS | result_limits.HEADS | result_reporting.HEADS}
_OUTPUT_CONTROLS.add(" ".join(report_warnings.HEAD))
_OUTPUT_CONTROLS.update(" ".join(k) for k in pin_reports.HEADS)
_OUTPUT_CONTROLS.update(" ".join(k) for k in layout_inputs.HEADS)
_OUTPUT_CONTROLS.update(virtual_connect.TYPED_COMMANDS)


class StatementParserMixin(StatementShapeParserMixin, DfmSpecParserMixin, PatternMatchParserMixin, PercParserMixin, RatioClauseParserMixin):
    """Statement CST dispatch and concrete statement-family handlers."""

    def _reject_incomplete_dfm_control(self, end):
        # A guarded control cannot fall back to an expression that consumes the next definition.
        i = dfm_control_suffix(self.tokens, end)
        if i is None:
            return
        stop = i
        if self.tokens[i+1].raw in {":", "::"} and self.tokens[i+2].type in {TT.NEWLINE, TT.EOF}:
            i, stop = i+1, i+2
        elif not self._field_definition(i):
            return
        t = self.tokens[i]
        raise ParseError("Incomplete DFM control statement", t.line, t.col, t,
                         recovery_end=stop, recovery_limit=stop)

    def _consume_head_from_statement_cst(self, expected_prefix=None):
        statement_cst = self._statement_cst_at_current()
        if statement_cst is None or statement_cst.head is None:
            return None, None
        if expected_prefix is not None and not statement_cst.head.matches_prefix(*expected_prefix):
            return None, None
        start = self._cur()
        if expected_prefix is not None:
            words = list(expected_prefix)
            next_idx = self.pos
            for offset, word in enumerate(expected_prefix):
                token = self.tokens[next_idx]
                if token.value != word:
                    return None, None
                next_idx += 1
                if offset + 1 < len(expected_prefix):
                    next_idx = self._next_non_newline_index(next_idx)
            self.pos = next_idx
            return start, words
        words = list(statement_cst.head.words)
        self.pos = statement_cst.body_start
        return start, words

    def _lookahead_statement_cst(self, mode):
        statement_cst = self._statement_cst_at_current(mode)
        if statement_cst is not None:
            return statement_cst
        token = self._cur()
        if token.type in (TT.EOF, TT.NEWLINE):
            return None
        if token.type == TT.SYMBOL and token.value in {"}", "]", ")"}:
            return None
        return self._segmenter.statement_cst(self.pos, mode)

    def _dispatch_statement_schema(self, mode, statement_cst=None):
        statement_cst = self._lookahead_statement_cst(mode) if statement_cst is None else statement_cst
        if statement_cst is None:
            return NO_UNIT_DISPATCH
        schema = STATEMENT_SCHEMA_REGISTRY.match(
            mode,
            statement_cst.head_words,
            parse_kind=statement_cst.parse_kind,
        )
        if schema is None:
            return NO_UNIT_DISPATCH
        return getattr(self, schema.parser_method)()

    def _parse_if_statement(self):
        statement_cst = self._active_statement_cst()
        mode = statement_cst.mode if statement_cst is not None else "macro"
        return self._parse_if_expr(mode)

    def _parse_preprocessor_from_cst(self):
        statement_cst = self._active_statement_cst()
        mode = statement_cst.mode if statement_cst is not None else "top"
        return self._parse_preprocessor(mode)

    def _parse_ifdef_from_preprocessor(self, mode=None):
        if mode is None:
            statement_cst = self._active_statement_cst()
            mode = statement_cst.mode if statement_cst is not None else "top"
        return self._ifdef_steps(mode)

    def _parse_expression_statement_from_cst(self):
        return self._parse_expression(stop_on_newline=True, context="scalar" if self._active_statement_cst("property") else "layer")

    def _parse_dictionary_statement(self):
        return self._parse_dictionary_directive(*match_tokens(self.tokens, self.pos))

    def _parse_statement_from_cst(self, mode, statement_cst):
        if statement_cst is None:
            return NO_UNIT_DISPATCH
        token = self._cur()
        if token.type == TT.RULE_COMMENT:
            return self._parse_rule_comment_statement()
        if token.type == TT.SYMBOL and token.value in {"}", "]", ")"}:
            return self._handle_closing_delimiter_statement(token)
        dispatched = self._dispatch_statement_schema(mode, statement_cst)
        if dispatched is not NO_UNIT_DISPATCH:
            return dispatched
        if statement_cst.parse_kind == "unknown":
            if mode in {"top", "rule", "macro"} and token.raw in width_selection.CMP:
                if width_selection.primary_at(self, self.pos) is not None:
                    return self._parse_expression(context="layer")
            if mode in {"top", "rule", "macro"} and token.type == TT.IDENT and token.value in extents.FIELDS:
                if extents.primary_at(self, self.pos) is not None:
                    return self._parse_expression(context="layer")
            if mode in {"top", "rule", "macro"} and token.type == TT.IDENT and token.value in directional_sizing.FIELDS:
                if directional_sizing.primary_at(self, self.pos) is not None:
                    return self._parse_expression(context="layer")
            if mode in {"top", "rule", "macro"} and token.type == TT.IDENT and token.value in push.FIELDS:
                if push.primary_at(self, self.pos) is not None:
                    return self._parse_expression(context="layer")
            return self._parse_unknown(mode)
        return NO_UNIT_DISPATCH

    def _parse_statement(self, mode):
        if mode == "macro" and self._at(TT.SYMBOL, "["):
            head = self._next_non_newline_index(self.pos + 1)
            if (self.tokens[head].type == TT.IDENT and self.tokens[head].value == "CONSTRAINT"
                    and self._next_non_newline_token(head + 1).type == TT.IDENT):
                return typed_directives.perc_current_density.program(self, self.pos)
        if mode == "top" and self._cur().type == TT.IDENT and self.tokens[self.pos+1].raw == ":":
            typed_directives.drc_rdb_select.reject_prefix(self)
        if mode in {"top", "rule", "macro"} and self._selections[0]:
            t = self._cur()
            if (t.raw in single_layer_selection.CMP or t.value in single_layer_selection.START) and single_layer_selection.primary_at(self, self.pos) is not None:
                return self._parse_expression(context="layer")
        if mode in {"top", "rule", "macro"} and self._neighbors[0]:
            t = self._cur()
            starts = t.raw in neighbor.CMP or t.value in neighbor.START
            if (starts or mode == "top" and t.type == TT.IDENT) and neighbor.primary_at(self, self.pos) is not None:
                if starts or not self._field_starts_statement(self.pos):
                    return self._parse_expression(context="layer")
        if mode == "top" and self._at(TT.IDENT, "IF"):
            end = self._misplaced_if_end()
            if end is not None:
                t = self._cur()
                d = self._warn("parser.misplaced_macro_if", "IF (...) { ... } requires a macro or property context", token=t)
                self.pos = end
                return ast.ErrorNode(message=str(d), skipped_text=self._slice(t.offset, self.tokens[end-1].end_offset),
                                     **self._loc(t))
        if mode == "rdb_header":
            return self._parse_rdb_header()
        if mode == "rdb_rows":
            if self._cur().type == TT.PREPROCESSOR:
                return self._ifdef_steps(mode)
            start = self.pos
            return self._rdb_mapping(self._rdb_layer(required=True), start)
        if self._cur().type == TT.PREPROCESSOR and mode in {"rule", "macro", "top"} and self._rdb_choice_at(self.pos):
            return self._parse_rdb_choice()
        local_control = mode in {"rule", "property"} and self._cur().value in {"DRC", "LAYOUT"}
        if mode in {"rule","property"} and self._cur().value in {"ERC","DFM","LVS","VIRTUAL"}:
            candidate = match_tokens(self.tokens,self.pos)
            local_control = candidate and (candidate[0].name in rule_selection.CHECK_SELECTIONS or
                                           candidate[0].name in virtual_connect.TYPED_COMMANDS)
        if ((mode in {"top", "macro"} or mode == "rule" and self._cur().value == "DFM" or local_control)
                and self._cur().type == TT.IDENT and (self._cur().value in STMT_STARTS or self._cur().value == "LITHO")
                and not self._segmenter.starts_assignment_at(self.pos) and not self._segmenter.starts_rule_check_at(self.pos, "top")):
            if self._cur().value == "PEX":
                thickness = parse_thickness(self)
                if thickness is not None:
                    return thickness
            hit = match_tokens(self.tokens, self.pos)
            if not hit and mode in {"top", "macro"}:
                partial = incomplete_tokens(self.tokens, self.pos, self._field_definition, self._prefix_boundary)
                if partial:
                    command, end = partial
                    if command.route != "prefix":
                        return self._parse_dictionary_directive(command, end)
                    if self._ends_command_prefix(end):
                        start = self._cur()
                        self.pos = end
                        return ast.Directive(keywords=command.name.split(), **self._loc(start))
                    if (self.tokens[end].type == TT.STRING or self.tokens[end].type == TT.IDENT and
                            (self.tokens[end+1].raw in {":", "::"} or self._compact_field_end(end, path=True) > end+1)):
                        return self._parse_dictionary_directive(command, end)
            if hit and hit[0].name == "DFM" and mode in {"top", "macro"}:
                self._reject_incomplete_dfm_control(hit[1])
            if hit and hit[0].name == "LITHO FILE":
                return self._parse_litho_file(hit[1])
            if hit and hit[0].name == "PEX XACT CONTROL":
                return parse_xact_control(self, hit[1])
            if hit and hit[0].name == "DFM PATTERN MATCH REPORT":
                return self._parse_pattern_report(*hit)
            if mode != "rule" and hit and hit[0].name == "DFM DATABASE":
                return parse_database(self, hit[1])
            if hit and hit[0].route in STATEMENT_ROUTES and (
                    mode in {"top", "macro"} or mode == "rule" and hit[0].name == "DFM ASSERT"
                    or hit[0].name in _OUTPUT_CONTROLS or hit[0].name in rule_selection.CHECK_SELECTIONS):
                return self._parse_dictionary_directive(*hit)
        if mode == "macro":
            if (self._at_ident("DEVICE") and self._peek().value not in {":", "::"}
                    and not device_layers.starts_at(self.tokens, self.pos)
                    and not self._field_definition(self.pos)):
                return self._parse_device()
            shape = self._pattern_macro_option(self.pos)
            if shape:
                return self._pattern_clause(shape)
            fragment = density.parse_fragment(self)
            if fragment is not None:
                return fragment
        if mode == "ratio_clause":
            if self._cur().type == TT.PREPROCESSOR:
                return self._ifdef_steps(mode)
            return self._parse_ratio_piece(self._ratio_piece_end(self.pos, True))
        if mode in {"macro", "rule"} and self._at(TT.IDENT, "RDB") and not self._field_definition(self.pos):
            if self._segmenter.starts_infix_line(self.pos):
                return self._parse_expression(context="layer")
            end = self._ratio_piece_end(self.pos, True)
            if end > self.pos:
                return self._parse_ratio_piece(end)
        if mode == "macro" and self._at(TT.SYMBOL, "<"):
            layers = []
            while self._at(TT.SYMBOL, "<"):
                end = self._segmenter.scan_name_end(self.pos + 1)
                if end is None or self.tokens[end].value != ">":
                    break
                self._advance()
                layers.append(self._parse_name())
                self._advance()
                self._skip_newlines()
            if layers:
                return ast.DeviceAuxLayers(layers)
        if mode == "property" and (self._at(TT.SYMBOL, ",") or self._at(TT.IDENT, "PROPERTY")
                                   or self._at(TT.IDENT, "HIDDEN") and self._peek().value == "PROPERTY"):
            keyword = self._advance().value
            if keyword == "HIDDEN":
                self._advance()
                keyword = "HIDDEN PROPERTY"
            self._skip_newlines()
            properties = [self._parse_name()]
            while self._match(TT.SYMBOL, ","):
                self._skip_newlines()
                properties.append(self._parse_name())
            return ast.PropertyDeclaration(keyword, properties)
        if self._at(TT.IDENT, "DFM") and self._peek().value == "SPEC":
            kind = self.tokens[self.pos+2].value
            if kind in {"VIA", "SVRF"}:
                return self._parse_dfm_spec_via() if kind == "VIA" else self._parse_local_svrf()
        if self._at(TT.IDENT, "TVF") and self._peek_non_newline().value == "FUNCTION":
            start = self._advance()
            self._skip_newlines()
            self._expect(TT.IDENT, "FUNCTION")
            self._skip_newlines()
            args = []
            if self._at(TT.IDENT, "EDGE") or self._at(TT.IDENT, "ERROR"):
                args.append(self._advance().value)
                self._skip_newlines()
            args.append(self._parse_name(preserve_case=True))
            self._skip_newlines()
            args.append(self._expect(TT.TVF_BODY, message="Expected [/* TVF script */]").raw)
            return ast.Directive(keywords=["TVF", "FUNCTION"], arguments=args, **self._loc(start))
        if mode == "perc_load":
            return self._parse_perc_load_item()
        if mode in _DFM_MODES:
            if self._cur().type == TT.PREPROCESSOR:
                return self._parse_preprocessor(mode)
            if self._cur().type == TT.RULE_COMMENT:
                return self._parse_rule_comment_statement()
            return self._parse_dfm_fill_clause(mode)
        statement_cst = self._statement_cst_at_current(mode)
        unit_stmt = self._parse_statement_from_cst(mode, statement_cst)
        if unit_stmt is not NO_UNIT_DISPATCH:
            return unit_stmt
        if statement_cst is not None:
            return self._parse_unknown(mode)
        token = self._cur()
        if token.type == TT.PREPROCESSOR:
            return self._parse_preprocessor(mode)
        closing_stmt = self._handle_closing_delimiter_statement(token)
        if closing_stmt is not NO_UNIT_DISPATCH:
            return closing_stmt
        return self._parse_unknown(mode)

    def _parse_litho_file(self, end):
        start = self._cur()
        self.pos = end
        name_start = self._next_non_newline_index()
        name = self._located_literal_field(path=False)
        if not name or not name.value:
            self._field_error("LITHO FILE requires a name", name_start, through_boundary=True)
        i = self._next_non_newline_index()
        if self.tokens[i].type != TT.LITHO_BODY:
            if self.tokens[i].raw == "[":
                self._field_error("Unterminated LITHO FILE block", i, through_boundary=True)
            self._field_error("LITHO FILE requires a bracketed parameter block", i, through_boundary=True)
        self.pos = i+1
        body = self._finish_node(ast.OperationClause(self._verbatim_tokens(i, self.pos)), i)
        return ast.Directive(keywords=["LITHO", "FILE"], arguments=[name, body], **self._loc(start))

    def _compact_field_end(self, start, *, path=False):
        i = start + 1
        braced = False
        while self.tokens[i].offset == self.tokens[i-1].end_offset:
            t = self.tokens[i]
            if t.type == TT.SYMBOL and t.value == "{" and self.tokens[i-1].raw == "$":
                braced = True
            elif braced and t.type == TT.SYMBOL and t.value == "}":
                braced = False
            elif not compact_field_part(t, path):
                break
            i += 1
        return i

    def _directive_infix(self, i, *, plain):
        if next_field_infix(self, i, {"BY"}):
            return True
        if self.tokens[i].type not in NAME_PART_TYPES:
            return False
        op = atom_end(self, i)
        if (op is None or not plain and op == i + 1
                or not field_head(self, op, {"AREA", "LENGTH", "PERIMETER", "ANGLE"})):
            return False
        comparison = self._next_non_newline_index(op + 1)
        if self.tokens[comparison].raw not in self._segmenter.config.comparison_symbols:
            return False
        rhs = self._next_non_newline_index(comparison + 1)
        return self._segmenter.can_start_expression_token(self.tokens[rhs]) and not self._field_definition(rhs)

    def _filename_infix(self, i):
        if not self._segmenter.starts_infix_line(i):
            return False
        # A complete command or a prefix COPY with its own input cannot use
        # the preceding filename as its left operand.
        op = i + 1
        following = match_tokens(self.tokens, op)
        if following and following[0].route in STATEMENT_ROUTES:
            return False
        if field_head(self, op, {"COPY", "MERGE", "AREA", "LENGTH", "PERIMETER", "ANGLE"}):
            rhs = self._next_non_newline_index(op + 1)
            if self._segmenter.can_start_expression_token(self.tokens[rhs]) and not self._field_definition(rhs):
                return False
        return True

    def _prefix_boundary(self, end):
        """Only split a stranded prefix at a real boundary, not an extension word."""
        token = self.tokens[end]
        if token.type in {TT.EOF, TT.NEWLINE, TT.PREPROCESSOR, TT.RULE_COMMENT} or token.raw == "}":
            return True
        if self._field_definition(end) or token.raw == "(" and self._segmenter.starts_infix_line(end):
            return True
        if self._directive_infix(end, plain=False):
            return True
        if token.type == TT.IDENT and (self.tokens[self._next_non_newline_index(end+1)].raw in {":", "::"} or
                                       self._compact_field_end(end, path=True) > end+1):
            return False
        return self._field_starts_statement(end)

    def _ends_command_prefix(self, end):
        if self._prefix_boundary(end):
            return True
        # A group can also be the input of MERGE or COPY. Resolve those heads first.
        if self.tokens[end].raw != "(" or atom_end(self, end) is None:
            return False
        i = end
        while self.tokens[i].raw == "(":
            i = self._next_non_newline_index(i + 1)
        if self._directive_infix(i, plain=True):
            return True
        token = self.tokens[i]
        return (token.type == TT.IDENT and token.value in self._segmenter.config.expression_prefix_words
                and (self.tokens[i+1].type in NAME_PART_TYPES or self.tokens[i+1].raw == "("))

    def _parse_dictionary_directive(self, command, end):
        start = self._cur()
        head = command.name.split()
        if tuple(head) in dfm_random.HEADS:
            return dfm_random.parse(self, head, end)
        if family := typed_directives.FAMILIES.get(tuple(head)):
            return family.parse(self, head, end)
        if tuple(head) in device_layers.HEADS:
            return device_layers.directive(self, head, end)
        if tuple(head) in lvs_devices.HEADS:
            return lvs_devices.parse(self, head, end)
        if lvs_reduce.applies(head):
            return lvs_reduce.parse(self, head, end)
        if tuple(head) in virtual_connect.HEADS:
            return virtual_connect.parse(self, head, end)
        if tuple(head) in layout_inputs.HEADS:
            return layout_inputs.parse(self, head, end)
        if tuple(head) in rule_selection.HEADS:
            return rule_selection.parse(self, head, end)
        if tuple(head) == report_warnings.HEAD:
            return report_warnings.parse(self, head, end)
        if tuple(head) in pin_reports.HEADS:
            return pin_reports.parse(self, head, end)
        if tuple(head) in result_limits.HEADS:
            return result_limits.parse(self, head, end)
        if tuple(head) in results_database.HEADS:
            return results_database.parse(self, head, end)
        if tuple(head) in result_reporting.HEADS:
            return result_reporting.parse(self, head, end)
        if tuple(head) in layout_exceptions.HEADS:
            return layout_exceptions.parse(self, head, end)
        if tuple(head) in result_magnification.HEADS:
            return result_magnification.parse(self, head, end)
        if tuple(head) in layout_preservation.HEADS:
            return layout_preservation.parse(self, head, end)
        if tuple(head) in layout_cell_lists.HEADS:
            return layout_cell_lists.parse(self,head,end)
        if tuple(head) in layout_edits.HEADS:
            return layout_edits.parse(self, head, end)
        if tuple(head) in layout_windows.HEADS:
            return layout_windows.parse(self,head,end)
        if tuple(head) in text_controls.HEADS:
            return text_controls.parse(self, head, end)
        if domain := GEOMETRY_TOLERANCES.get(tuple(head)):
            self.pos = end
            value = measure_argument(self, (), command.name, "an angle" if domain == "angle" else "a " + domain,
                                     numeric=True, keep_next=True)
            no_extra_field(self, command.name)
            return ast.Directive(keywords=head, arguments=[value], **self._loc(start))
        if command.route == "filename":
            self.pos = end
            node = ast.Directive(keywords=head, **self._loc(start))
            sites = []
            while True:
                i = self._next_non_newline_index()
                if node.arguments and i != self.pos:
                    break
                if node.arguments and self._directive_infix(i, plain=True):
                    break
                t = self.tokens[i]
                if (t.type == TT.IDENT and self._compact_field_end(i,path=True) == i+1
                        and (self._field_starts_statement(i) or self._filename_infix(i))):
                    break
                name = self._literal_field(path=True)
                if name is None:
                    break
                if t.type == TT.STRING and not closed_string(t.raw):
                    raise ParseError("Unterminated quoted filename", t.line, t.col, t,
                                     recovery_end=i+1, recovery_limit=i+1)
                node.arguments.append(QuotedScalar(name))
                sites.append(self._finish_node(ast.LayerRef(name),i))
            node._argument_sites = tuple(sites)
            return node
        if command.name == "LABEL ORDER":
            statement = self._statement_cst_at_current()
            stop = statement.end if statement else self._segmenter.layer_list_end(end, connect_options=False)
            self.pos = end
            layers, sites = [], []
            while (i := self._next_non_newline_index(self.pos)) < stop:
                self.pos = i
                tail = self._segmenter.layer_name_tail(i) if self.tokens[i].type in NAME_PART_TYPES else i+1
                if i+1 < tail <= stop and self.tokens[tail-1].type != TT.SYMBOL:
                    layers.append(self._parse_name())
                else:
                    layers.append(self._parse_scalar_argument())
                sites.append(self._finish_node(ast.LayerRef(layers[-1]), i))
            node = ast.Directive(keywords=head, arguments=layers, **self._loc(start))
            node._argument_sites = tuple(sites)
            return node
        head_start = self.pos
        self.pos = end
        precision = tuple(head) in PRECISION_HEADS
        values = PrecisionArguments() if precision else []
        if command.route == "prefix":
            # A protected suffix such as DENSITY-X is one literal, not DENSITY.
            if self.tokens[end].type == TT.STRING or self.tokens[end+1].raw in {":", "::"}:
                values.append(self._parse_scalar_argument())
            else:
                self.pos = self._compact_field_end(end, path=True)
                values.append(QuotedScalar("".join(t.raw for t in self.tokens[end:self.pos])))
        layout_system = tuple(head) in layout_inputs.SYSTEMS
        quoted = command.route == "quoted"
        incomplete = command.route == "incomplete"
        guard_first = incomplete or command.name == "LVS BOX CUT EXTENT" or command.name.startswith("LVS SPICE ")
        sites = [] if layout_system or quoted or precision else None
        named = NAMED_DIRECTIVES.get(command.name)
        compact = precision or bool(named)
        while True:
            i = self._next_non_newline_index(self.pos)
            token = self.tokens[i]
            if token.type in (TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT) or (
                    token.type == TT.SYMBOL and token.value in {"}", "]", ")", "{"}):
                break
            if self._segmenter.starts_assignment_at(i) or self._segmenter.starts_rule_check_at(i, "top"):
                break
            # Binary defaults carry case-sensitive filenames and cell affixes.
            # A value can itself spell an option, so check the prefix grammar.
            if (command.name == "DFM DEFAULTS" and len(values) >= 3 and values[0] == "RDB"
                    and values[1] in ("GDS", "OASIS") and values[-1] in ("FILE", "PREFIX", "APPEND")
                    and not matches_defaults(values)):
                literal = self._literal_field(path=True)
                if literal is not None:
                    values.append(literal)
                    continue
            field_end = self._compact_field_end(i) if compact and token.type != TT.STRING else i+1
            option = token.type == TT.IDENT and command.forms and any(
                form[:len(values)+1] == (*values, token.value) for form in command.forms)
            if layout_system and not values and token.type == TT.IDENT and token.value in LAYOUT_FORMATS:
                option = True
            if command.route == "closed" and not option and self._directive_infix(i, plain=True):
                break
            if ((values or guard_first) and (incomplete or quoted or precision)
                    and not option and next_field_infix(self, i)):
                break
            if command.name == "DFM DEFAULTS" and token.type in (TT.IDENT, TT.NUMBER, TT.STRING):
                option = matches_defaults([*values, token.value], partial=True)
            keyword = token.type == TT.IDENT and field_end == i+1 and (
                named == "cell_text" and (len(values), token.value) in {(1, "PRIMARY"), (1, "LVS_SUPPLY"), (2, "LVS_SUPPLY")}
                or named == "property" and len(values) == 1 and token.value in PROPERTY_MATCH)
            # A property or cell name uses the source spelling, not the lexer's
            # keyword abbreviation (for example, the identifier "prop").
            required_name = named == "property" and len(values) < property_name_count(values)
            if keyword or (named and token.type == TT.IDENT and (i == self.pos or required_name)
                           and (token.raw or token.value).upper() != token.value):
                option = True
            if (token.type == TT.IDENT and not option and field_end == i+1
                    and (match_tokens(self.tokens, i) or self._segmenter.starts_line_statement_at(i))):
                break
            if precision and values.read_number(self, i, sites):
                continue
            minimum = 1 if compact else 0 if incomplete else command.min_args
            continuation = precision and len(values) == 1 and (
                token.type in {TT.NUMBER, TT.IDENT} or token.raw in {"$", "+", "-"})
            if (head[0] == "RESISTANCE" and token.raw == "[" and values
                    and not isinstance(values[-1], ast.OperationClause)):
                continuation = True
            if layout_system and len(values) == 1 and token.type == TT.STRING:
                continuation = type(values[0]) is str and values[0] in OPENACCESS_FORMATS
            if i != self.pos and not option and not continuation and not named and len(values) >= minimum:
                break
            if quoted and token.type == TT.STRING and not closed_string(token.raw):
                raise ParseError("Unterminated quoted argument", token.line, token.col, token,
                                 recovery_end=i+1, recovery_limit=i+1)
            self.pos = i
            if compact and token.type != TT.STRING:
                self.pos = field_end
                numeric = precision or named == "property" and len(values) >= property_name_count(values)
                if keyword:
                    values.append(token.value)
                elif numeric and field_end == i+1 and token.type == TT.NUMBER:
                    values.append(token.value)
                elif (numeric and field_end == i+2 and token.raw in {"+", "-"}
                      and self.tokens[i+1].type == TT.NUMBER):
                    values.append(self.tokens[i+1].value * (-1 if token.raw == "-" else 1))
                else:
                    values.append("".join(str(t.raw) for t in self.tokens[i:field_end]))
            elif token.type == TT.SYMBOL and token.value in {"(", "["}:
                # TABLE and MATRIX data can nest brace groups inside the function body.
                braced = command.name == "DFM FUNCTION" and token.value == "["
                depth = [")" if token.value == "(" else "]"]
                self._advance()
                while depth:
                    t = self._cur()
                    if t.type in (TT.EOF, TT.PREPROCESSOR) or (
                            not braced and t.type == TT.SYMBOL and t.value in {"}", "{"}):
                        raise ParseError("Unterminated directive argument", t.line, t.col, t)
                    self._advance()
                    if t.type == TT.SYMBOL and t.value in {"[", "("}:
                        depth.append("]" if t.value == "[" else ")")
                    elif t.type == TT.SYMBOL and t.value == "{":
                        depth.append("}")
                    elif t.type == TT.SYMBOL and t.value in {"]", ")", "}"} and t.value != depth.pop():
                        raise ParseError("Mismatched directive argument delimiter", t.line, t.col, t)
                values.append(self._operation_clause(i, self.pos))
            else:
                values.append(self._parse_scalar_argument())
            if sites is not None:
                sites.append(self._finish_node(ast.LayerRef(values[-1]), i))
        head_size = len(head)
        legacy_quoted = quoted and not command.name.endswith(" LAYOUT NETLIST")
        if (legacy_quoted or command.route == "closed" or tuple(head) == layout_inputs.SYSTEM) and head[0] in _DIRECTIVE_HEADS:
            # Keep the historic Directive keyword/argument split for existing consumers.
            remaining = head[1:] + values
            legacy = head[:1]
            while (remaining and (not quoted or len(legacy) < head_size) and type(remaining[0]) is str
                   and remaining[0] in self._segmenter.config.directive_secondary_words):
                legacy.append(remaining.pop(0))
            if quoted or len(legacy) >= head_size:
                head, values = legacy, remaining
        node = ast.Directive(keywords=head, arguments=values, **self._loc(start))
        if quoted:
            # Legacy directives expose some command words as positional arguments.
            indices = [i for i in range(head_start, end) if self.tokens[i].type == TT.IDENT]
            prefix = [self._finish_node(ast.LayerRef(word), i, i+1)
                      for word, i in zip(values, indices[len(head):])]
            node._argument_sites = tuple(prefix + sites)
        elif layout_system or precision:
            node._argument_sites = tuple(sites[len(head)-head_size:])
        return node

    def _handle_closing_delimiter_statement(self, token):
        if token.type != TT.SYMBOL or token.value not in {"}", "]", ")"}:
            return NO_UNIT_DISPATCH
        if self.strict:
            raise ParseError(
                f"Unexpected closing delimiter {token.value!r}",
                token.line,
                token.col,
                token,
            )
        self._advance()
        return None

    def _parse_rule_comment_statement(self):
        self._advance()
        return None
