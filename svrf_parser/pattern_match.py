"""Grammar shared by pattern matching operations, their clause macros, and layer maps."""

from . import ast
from .clause_fields import ClauseFieldParserMixin
from .modifiers import QuotedScalar
from .tokens import TokenType as TT


PATTERN_OPTIONS = {
    "MARKER": "marker_name", "BBOX_MARKER": "optional_layer",
    "MATCHED_MARKER": "marker_layer", "DRAWN_MARKER": "marker_layer", "DONT_CARE_MARKER": "marker_layer",
    "LAYER_MAP_SPEC": "map_name", "EXCLUDE_PATTERN_LAYERS": "layers",
    "PROPERTIES": "properties", "TRAITS": "traits", "KEYS": "strings",
    "MAG": "scale", "MAGNIFICATION": "scale",
}
PATTERN_TRAITS = frozenset({"MATCH_ID", "MATCH_ORIENT", "MATCH_TYPE"})
_MARKERS = frozenset({"marker_name", "optional_layer", "marker_layer"})


class PatternMatchParserMixin(ClauseFieldParserMixin):
    def _pattern_expect(self, kind, value):
        if not self._take_field_token(kind, value):
            self._field_error(f"Expected {value} in pattern match")

    def _pattern_name(self, *, quoted=False):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if self._field_definition(i) or not (t.type == TT.STRING or not quoted and t.type == TT.NUMBER):
            self._field_error("Expected a quoted name" if quoted else "Expected a quoted or numeric pattern layer")
        self.pos = i + 1
        return self._finish_node(ast.StringLiteral(t.value if t.type == TT.STRING else t.raw), i)

    def _pattern_spec_name(self):
        i = self._next_non_newline_index()
        if self.tokens[i].type not in {TT.IDENT, TT.STRING} or self._field_definition(i):
            self._field_error("Expected a pattern layer map name")
        self.pos = i
        return self._finish_node(ast.StringLiteral(self._parse_name()), i)

    def _parse_pattern_map(self):
        self._consume_head_from_statement_cst()
        spec_name = self._pattern_spec_name().value
        begin = self._next_non_newline_index()
        self._pattern_expect(TT.IDENT, "MAP")
        bracket = self._next_non_newline_index()
        self._pattern_expect(TT.SYMBOL, "[")
        items = []
        while not self._take_field_token(TT.SYMBOL, "]"):
            row = self._next_non_newline_index()
            pattern = self._pattern_name()
            layout = None
            if self._take_field_token(TT.SYMBOL, "("):
                i = self._next_non_newline_index()
                t = self.tokens[i]
                if self._field_definition(i) or t.type not in {TT.NUMBER, TT.IDENT, TT.STRING}:
                    self._field_error("Expected a layout layer in pattern map")
                self.pos = i
                if t.type == TT.IDENT:
                    layout = ast.LayerRef(self._parse_name())
                else:
                    self._advance()
                    layout = ast.StringLiteral(t.value) if t.type == TT.STRING else ast.NumberLiteral(t.value)
                self._finish_node(layout, i)
                self._pattern_expect(TT.SYMBOL, ")")
            items.append(self._finish_node(ast.PatternMapEntry(pattern, layout), row))
        if not items:
            self._field_error("Pattern layer map requires at least one entry", self.pos-1)
        group = self._finish_node(ast.BracketExpr(items), bracket)
        clause = self._finish_node(ast.DfmClause(["MAP"], [group]), begin)
        return ast.DfmSpec(kind="PATTERN MATCH", variant="LAYER_MAP", name=spec_name, body=[clause])

    def _pattern_option_at(self, i):
        t = self.tokens[i]
        shape = PATTERN_OPTIONS.get(t.value) if t.type == TT.IDENT else None
        return shape if shape and not self._field_definition(i) else None

    def _pattern_macro_option(self, i):
        shape = self._pattern_option_at(i)
        if not shape:
            return None
        j = self._next_non_newline_index(i + 1)
        t = self.tokens[j]
        if shape in {"layers", "traits", "strings", "properties"}:
            return shape if (t.type == TT.SYMBOL and t.value == "[" or
                             shape == "properties" and t.type == TT.IDENT and t.value in {"ALL", "NONE"}) else None
        if shape == "marker_name":
            return shape if t.type == TT.STRING else None
        if shape == "marker_layer":
            return shape if t.type == TT.SYMBOL and t.value == "(" else None
        if shape == "optional_layer":
            return None if t.type == TT.IDENT and t.value in self._segmenter.config.infix_words else shape
        if not self._can_start_expression_token(t) or self._field_definition(j) or (
                t.type == TT.IDENT and t.value in self._segmenter.config.infix_words):
            return None
        return shape

    def _pattern_clause(self, shape):
        i = self.pos
        key = self._advance().value
        keys = ["MAGNIFICATION" if shape == "scale" else key]
        args = []
        if shape == "marker_name":
            args.append(self._pattern_name(quoted=True))
        elif shape in {"marker_layer", "optional_layer"}:
            j = self._next_non_newline_index()
            grouped = self.tokens[j].type == TT.SYMBOL and self.tokens[j].value == "("
            if grouped and shape == "optional_layer" and j != self.pos:
                k = self._next_non_newline_index(j+1)
                grouped = (self.tokens[k].type in {TT.STRING, TT.NUMBER}
                           and self.tokens[self._next_non_newline_index(k+1)].value == ")")
            if grouped:
                self.pos = j + 1
                args.append(self._pattern_name())
                self._pattern_expect(TT.SYMBOL, ")")
            elif shape == "marker_layer":
                self._field_error("Expected ( in pattern match")
        elif shape == "map_name":
            args.append(self._pattern_spec_name())
        elif shape == "scale":
            j = self._next_non_newline_index()
            t = self.tokens[j]
            if (not self._can_start_expression_token(t) or t.type == TT.STRING or self._field_definition(j)
                    or self._pattern_option_at(j) or j != self.pos and self._starts_line_statement_at(j)):
                self._field_error("Expected a magnification value")
            self.pos = j
            args.append(self._parse_expression(35, context="scalar"))
        elif shape == "properties" and (self._take_field_token(TT.IDENT, "ALL") or self._take_field_token(TT.IDENT, "NONE")):
            keys.append(self.tokens[self.pos-1].value)
        else:
            j = self._next_non_newline_index()
            self._pattern_expect(TT.SYMBOL, "[")
            items = []
            while not self._take_field_token(TT.SYMBOL, "]"):
                if shape == "traits":
                    k = self._next_non_newline_index()
                    t = self.tokens[k]
                    if t.type != TT.IDENT or t.value not in PATTERN_TRAITS or self._field_definition(k):
                        self._field_error("Expected a pattern match trait")
                    self.pos = k + 1
                    items.append(self._finish_node(ast.OperationClause(t.value), k))
                else:
                    items.append(self._pattern_name(quoted=shape != "layers"))
            if not items:
                self._field_error("Pattern option list cannot be empty", self.pos-1)
            args.append(self._finish_node(ast.BracketExpr(items), j))
        return self._finish_node(ast.DfmClause(keys, args), i)

    def _parse_pattern_report(self, command, end):
        start = self._cur()
        self.pos = end
        args = []
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if self._take_field_token(TT.IDENT, "FIXED_PROP_VALUES"):
            self._field_error("Expected a count layer before FIXED_PROP_VALUES", i)
        if (t.type in {TT.STRING, TT.IDENT, TT.NUMBER} and not self._field_definition(i)
                and not (t.type == TT.IDENT and i != end and self._field_starts_statement(i))):
            self.pos = i
            layer = self._parse_name()
            args.append(QuotedScalar(layer) if t.type == TT.STRING else layer)
            filename = self._literal_field("FIXED_PROP_VALUES", path=True)
            if filename is None:
                j = self._next_non_newline_index()
                if self._take_field_token(TT.IDENT, "FIXED_PROP_VALUES"):
                    self._field_error("Expected a filename before FIXED_PROP_VALUES", j)
            else:
                args.append(filename)
                if self._take_field_token(TT.IDENT, "FIXED_PROP_VALUES"):
                    args.append("FIXED_PROP_VALUES")
                    j = self._next_non_newline_index()
                    if self._take_field_token(TT.IDENT, "FIXED_PROP_VALUES"):
                        self._field_error("Duplicate pattern report option", j)
        return ast.Directive(keywords=command.name.split(), arguments=args, **self._loc(start))

    def _parse_pattern_import(self, start, op_name, schema, modifier_starters):
        a = self._next_non_newline_index()
        if not (self._take_field_token(TT.IDENT, "PMDB") or self._take_field_token(TT.IDENT, "EMBEDDED")):
            self._field_error("Expected PMDB or EMBEDDED in pattern import")
        kind = self.tokens[a].value
        i = self._next_non_newline_index()
        value = self._literal_field("INVALID_PATTERNS", path=kind == "PMDB")
        if not value:
            self._field_error("Expected a pattern library source", i)
        source = self._finish_node(ast.StringLiteral(str(value)), i)
        clauses = [self._finish_node(ast.DfmClause([kind], [source]), a)]
        j = self._next_non_newline_index()
        if self._take_field_token(TT.IDENT, "INVALID_PATTERNS"):
            if not (self._take_field_token(TT.IDENT, "ERROR") or self._take_field_token(TT.IDENT, "WARNING")):
                self._field_error("Expected ERROR or WARNING in pattern import")
            clauses.append(self._finish_node(ast.DfmClause(["INVALID_PATTERNS", self.tokens[self.pos-1].value]), j))
            k = self._next_non_newline_index()
            if self.tokens[k].type == TT.IDENT and self.tokens[k].value == "INVALID_PATTERNS" and not self._field_definition(k):
                self._field_error("Duplicate pattern import option")
        return ast.DRCOp(op=op_name, modifiers=clauses, **self._loc(start))

    def _parse_pattern_match(self, start, op_name, schema, modifier_starters):
        self._pattern_expect(TT.IDENT, "UNMERGED")
        i = self._next_non_newline_index()
        t = self.tokens[i]
        macro = t.type == TT.IDENT and t.value in {"CMACRO", "FMACRO"}
        if (not self._can_start_expression_token(t) or self._field_definition(i) or self._pattern_option_at(i)
                or not macro and i != self.pos and self._starts_line_statement_at(i)):
            self._field_error("Expected a pattern library layer")
        self.pos = i
        if macro:
            layer = self._finish_node(self._parse_macro_invocation(inline=True, stop_words=PATTERN_OPTIONS), i)
        else:
            layer = self._parse_expression(50, context="layer")
        clauses = []
        seen = set()
        while True:
            j = self._next_non_newline_index()
            shape = self._pattern_option_at(j)
            if shape is None:
                break
            slot = "marker" if shape in _MARKERS else shape
            if slot in seen:
                self._field_error("Duplicate pattern match option")
            seen.add(slot)
            self.pos = j
            clauses.append(self._pattern_clause(shape))
        if "marker" not in seen and not macro:
            self._field_error("Expected a pattern output marker")
        return ast.DRCOp(op=op_name, operands=[layer], modifiers=clauses, **self._loc(start))
