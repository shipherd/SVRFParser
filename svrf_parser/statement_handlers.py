"""Statement parsing handlers for the live parser path."""

from __future__ import annotations

from . import ast
from . import layout_inputs, pin_reports, report_warnings, result_limits, result_reporting, results_database, rule_selection
from . import virtual_connect
from . import directional_sizing, extents, layout_cell_lists, layout_exceptions, layout_preservation, layout_windows, neighbor, result_magnification, single_layer_selection, push, width_selection
from .command_dictionary import GEOMETRY_TOLERANCES, LAYOUT_FORMATS, NAMED_DIRECTIVES, OPENACCESS_FORMATS, PROPERTY_MATCH, STMT_STARTS, match_tokens, property_name_count
from .measurement_fields import argument as measure_argument, no_extra_field
from .keywords import _DIRECTIVE_HEADS
from .exceptions import ParseError
from .name_syntax import NAME_PART_TYPES
from .modifiers import QuotedScalar
from .dfm_spec_parser import DfmSpecParserMixin, _DFM_MODES
from .pattern_match import PatternMatchParserMixin
from .pex_thickness import parse_thickness
from .pex_control import parse as parse_xact_control
from .dfm_defaults import matches_defaults
from .dfm_database import parse as parse_database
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
                and self._cur().type == TT.IDENT and self._cur().value in STMT_STARTS
                and not self._segmenter.starts_assignment_at(self.pos) and not self._segmenter.starts_rule_check_at(self.pos, "top")):
            if self._cur().value == "PEX":
                thickness = parse_thickness(self)
                if thickness is not None:
                    return thickness
            hit = match_tokens(self.tokens, self.pos)
            if hit and hit[0].name == "PEX XACT CONTROL":
                return parse_xact_control(self, hit[1])
            if hit and hit[0].name == "DFM PATTERN MATCH REPORT":
                return self._parse_pattern_report(*hit)
            if mode != "rule" and hit and hit[0].name == "DFM DATABASE":
                return parse_database(self, hit[1])
            if hit and (mode in {"top", "macro"} or hit[0].name in _OUTPUT_CONTROLS or hit[0].name in rule_selection.CHECK_SELECTIONS) and hit[0].route in {"closed", "statement", "filename"}:
                return self._parse_dictionary_directive(*hit)
        if mode == "macro":
            shape = self._pattern_macro_option(self.pos)
            if shape:
                return self._pattern_clause(shape)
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

    def _compact_field_end(self, start, *, path=False):
        i = start + 1
        braced = False
        while self.tokens[i].offset == self.tokens[i-1].end_offset:
            t = self.tokens[i]
            if t.type == TT.SYMBOL and t.value == "{" and self.tokens[i-1].raw == "$":
                braced = True
            elif braced and t.type == TT.SYMBOL and t.value == "}":
                braced = False
            elif t.type not in {TT.IDENT, TT.NUMBER} and not (
                    t.type == TT.SYMBOL and (t.value in {".", "/", "\\", ":", "::", "$", "-", "+", "~", "?", "*"}
                                             or path and t.value == "%")):
                break
            i += 1
        return i

    def _parse_dictionary_directive(self, command, end):
        start = self._cur()
        head = command.name.split()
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
        if tuple(head) in layout_windows.HEADS:
            return layout_windows.parse(self,head,end)
        if domain := GEOMETRY_TOLERANCES.get(tuple(head)):
            self.pos = end
            value = measure_argument(self, (), command.name, "an angle" if domain == "angle" else "a distance",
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
                t = self.tokens[i]
                if (t.type == TT.IDENT and self._compact_field_end(i,path=True) == i+1
                        and (self._field_starts_statement(i) or self._segmenter.starts_infix_line(i))):
                    break
                name = self._literal_field(path=True)
                if name is None:
                    break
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
        self.pos = end
        values = []
        precision = command.name in {"PRECISION", "LAYOUT PRECISION", "DRC RESULTS DATABASE PRECISION"}
        layout_system = tuple(head) in layout_inputs.SYSTEMS
        system_sites = [] if layout_system else None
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
            field_end = self._compact_field_end(i) if compact and token.type != TT.STRING else i+1
            option = token.type == TT.IDENT and command.forms and any(
                form[:len(values)+1] == (*values, token.value) for form in command.forms)
            if layout_system and not values and token.type == TT.IDENT and token.value in LAYOUT_FORMATS:
                option = True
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
            minimum = 1 if compact else command.min_args
            continuation = precision and len(values) == 1 and (
                token.type == TT.NUMBER or token.raw in {"$", "+", "-"})
            if layout_system and len(values) == 1 and token.type == TT.STRING:
                continuation = type(values[0]) is str and values[0] in OPENACCESS_FORMATS
            if i != self.pos and not option and not continuation and not named and len(values) >= minimum:
                break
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
                depth = [")" if token.value == "(" else "]"]
                self._advance()
                while depth:
                    t = self._cur()
                    if t.type in (TT.EOF, TT.PREPROCESSOR) or (t.type == TT.SYMBOL and t.value in {"}", "{"}):
                        raise ParseError("Unterminated directive argument", t.line, t.col, t)
                    self._advance()
                    if t.type == TT.SYMBOL and t.value in {"[", "("}:
                        depth.append("]" if t.value == "[" else ")")
                    elif t.type == TT.SYMBOL and t.value in {"]", ")"} and t.value != depth.pop():
                        raise ParseError("Mismatched directive argument delimiter", t.line, t.col, t)
                values.append(self._operation_clause(i, self.pos))
            else:
                values.append(self._parse_scalar_argument())
            if layout_system:
                system_sites.append(self._finish_node(ast.LayerRef(values[-1]), i))
        if (command.route == "closed" or tuple(head) == layout_inputs.SYSTEM) and head[0] in _DIRECTIVE_HEADS:
            # Keep the historic Directive keyword/argument split for existing consumers.
            remaining = head[1:] + values
            legacy = head[:1]
            while remaining and type(remaining[0]) is str and remaining[0] in self._segmenter.config.directive_secondary_words:
                legacy.append(remaining.pop(0))
            if len(legacy) >= len(head):
                head, values = legacy, remaining
        node = ast.Directive(keywords=head, arguments=values, **self._loc(start))
        if layout_system:
            node._argument_sites = tuple(system_sites[len(head)-2:])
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
