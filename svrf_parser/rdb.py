"""Positional results-database grammars. A destination is never a layer operand."""

from . import ast
from .ascii_format import valid_opening_line
from .rdb_def import RdbDefParserMixin
from .exceptions import ParseError
from .modifiers import QuotedScalar
from .tokens import TokenType as TT

_CONDITIONAL = frozenset({"#IFDEF", "#IFNDEF", "#IFDEF_EXP"})

# Modes: filename, NULL, CSG, binary layout. Slot names identify exclusive alternatives.
RDB_OPTIONS = {
    "NODAL": ("FN", "nodal", "", "nodal"), "NOPSEUDO": ("FC", "flag", "", "hierarchy"),
    "TOP": ("FCB", "flag", "", "hierarchy"), "NOEMPTY": ("F", "flag", "", "noempty"),
    "OUTPUT": ("F", "flag", "", "output"), "MAXIMUM": ("FB", "maximum", "", "maximum"),
    "JOINED": ("F", "flag", "", "joined"), "ALL": ("F", "flag", "CELLS", "cells"),
    "TRANSITION": ("F", "flag", "", "cells"), "SAME": ("F", "flag", "CELL", "same"),
    "ABUT": ("F", "flag", "ALSO", "abut"), "RESULT": ("F", "literal", "CELLS", "result"),
    "CHECKNAME": ("F", "literal", "", "checkname"), "COMMENT": ("FNC", "literal", "", ""),
    "ANNOTATE": ("FNC", "annotation", "", ""), "CELL": ("F", "flag", "SPACE", "space"),
    "HIGHPREC": ("F", "flag", "", "highprec"), "QUOTENAMES": ("FNC", "flag", "", "quotenames"),
    "PSEUDO": ("B", "flag", "", "hierarchy"), "USER": ("B", "flag", "", "hierarchy"),
    "USERMERGED": ("B", "flag", "", "hierarchy"), "COMBINE": ("B", "flag", "", "hierarchy"),
    "KEEPEMPTY": ("B", "flag", "", "keepempty"), "NOEMPTYDB": ("B", "flag", "", "noemptydb"),
    "PREFIX": ("B", "affix", "", "prefix"), "APPEND": ("B", "affix", "", "append"),
    "AUTOREF": ("B", "optional", "", "compaction"), "PROPERTIES": ("B", "flag", "", "compaction"),
    "METACELL": ("B", "literal", "", "metacell"),
}


class RdbParserMixin(RdbDefParserMixin):
    def _rdb_after_line(self, i):
        while self.tokens[i].type not in {TT.NEWLINE, TT.EOF}:
            i += 1
        return self._next_non_newline_index(i)

    def _rdb_choice_at(self, start):
        if self.tokens[start].value not in _CONDITIONAL:
            return False
        i = start
        for boundary in ("#ELSE", "#ENDIF"):
            i = self._rdb_after_line(i)
            for word in ("DFM", "RDB"):
                if self.tokens[i].type != TT.IDENT or self.tokens[i].value != word:
                    return False
                i = self._next_non_newline_index(i+1)
            if self.tokens[i].type != TT.IDENT or self.tokens[i].value not in {"GDS", "OASIS"}:
                return False
            i = self._next_non_newline_index(i+1)
            if self.tokens[i].type not in {TT.STRING, TT.IDENT, TT.NUMBER} and self.tokens[i].raw not in {"$", "/", ".", "~", "\\", "%"}:
                return False
            i = self._next_non_newline_index(i+1 if self.tokens[i].type == TT.STRING else self._compact_field_end(i, path=True))
            if self.tokens[i].type != TT.PREPROCESSOR or self.tokens[i].value != boundary:
                return False
        return True

    def _parse_rdb_header(self):
        self._rdb_expect(TT.IDENT, "DFM")
        self._rdb_expect(TT.IDENT, "RDB")
        i = self._next_non_newline_index()
        fmt = self.tokens[i].value
        self._rdb_expect(TT.IDENT, fmt)
        return ast.RdbLayoutHeader(fmt, self._rdb_destination(binary=True))

    def _parse_rdb_choice(self):
        i = self.pos
        header = self._finish_node(self._parse_ifdef("rdb_header"), i)
        choice = self._finish_node(ast.RdbLayoutChoice(header), i)
        return self._rdb_tail(self.tokens[i], "DFM RDB", "B", [], choice)

    def _rdb_conditional_rows(self, i, required):
        # Commit only when every branch contains mapping syntax, never a separate operation.
        depth = 0
        found = mapped = False
        while i < self.length:
            t = self.tokens[i]
            if t.type == TT.PREPROCESSOR:
                if t.value in _CONDITIONAL:
                    depth += 1
                elif t.value == "#ENDIF":
                    depth -= 1
                    if not depth:
                        return found and (mapped or required)
                elif t.value != "#ELSE":
                    return False
                i = self._rdb_after_line(i)
                continue
            if t.type not in {TT.IDENT, TT.STRING} or self._field_definition(i) or self._rdb_key(i) or self._field_starts_statement(i):
                return False
            i = self._segmenter.scan_name_end(i)
            n = 0
            while n < 2 and self.tokens[i].type == TT.NUMBER:
                i += 1
                n += 1
            if self.tokens[i].type != TT.NEWLINE:
                return False
            found = True
            mapped |= n > 0
            i = self._next_non_newline_index(i)
        return False

    def _rdb_key(self, i):
        t = self.tokens[i]
        return t.value if t.type == TT.IDENT and t.value in RDB_OPTIONS and not self._field_definition(i) else None

    def _rdb_layer(self, required):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        grouped = t.type == TT.SYMBOL and t.value == "("
        if (not grouped and t.type not in {TT.IDENT, TT.STRING, TT.NUMBER} or self._field_definition(i)
                or self._rdb_key(i) or t.type == TT.IDENT and t.value in {"NULL", "CSG"}
                or t.type == TT.IDENT and self._field_starts_statement(i)
                or i != self.pos and not required and not self._segmenter.continues_copy_input(self.pos)):
            if required:
                self._field_error("Expected an input layer in DFM RDB")
            return None
        self.pos = i
        if grouped:
            return self._parse_expression(50, context="layer")
        if t.type == TT.STRING:
            self._advance()
            return self._finish_node(ast.StringLiteral(t.value), i)
        return self._finish_node(ast.LayerRef(self._parse_name()), i)

    def _rdb_text(self, optional=False):
        i = self._next_non_newline_index()
        value = None if self._rdb_key(i) and self._compact_field_end(i, path=True) == i+1 else self._literal_field(path=True)
        if value is None:
            if optional:
                return None
            self._field_error("Expected a literal field in DFM RDB")
        return self._finish_node(ast.StringLiteral(str(value)), i)

    def _rdb_destination(self, binary):
        i = self._next_non_newline_index()
        keyword = "DEFAULT" if binary else "NULL"
        bare = self.tokens[i].type == TT.IDENT and self._compact_field_end(i, path=True) == i+1
        if bare and self._take_field_token(TT.IDENT, keyword):
            return self._finish_node(ast.RdbDestination(keyword), i)
        value = None if bare and self._rdb_key(i) else self._literal_field(path=True)
        if value is None and not binary:
            t = self.tokens[self.pos-1]
            return ast.RdbDestination("INHERITED", filename=self.filename).set_span(
                t.end_line, t.end_col, t.end_line, t.end_col, t.end_offset, t.end_offset, "")
        if not value:
            self._field_error("Expected an output filename in DFM RDB", i)
        words = value.split(None, 1)
        pipe = binary and isinstance(value, QuotedScalar) and words and words[0].upper() == "PIPE"
        if pipe and len(words) != 2:
            self._field_error("Expected a command in a quoted PIPE destination", i)
        return self._finish_node(ast.RdbDestination("PIPE" if pipe else "FILE", str(value)), i)

    def _rdb_expect(self, kind, text):
        if not self._take_field_token(kind, text):
            self._field_error(f"Expected {text} in DFM RDB")

    def _rdb_annotation(self):
        a = self._next_non_newline_index()
        self._rdb_expect(TT.SYMBOL, "[")
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if t.type not in {TT.STRING, TT.IDENT, TT.NUMBER}:
            self._field_error("Expected an annotation name in DFM RDB")
        eq = self._next_non_newline_index(i+1)
        val = self._next_non_newline_index(eq+1) if self.tokens[eq].value == "=" else eq
        if self._field_definition(i) and self.tokens[val].type != TT.STRING:
            self._field_error("Expected a quoted annotation value in DFM RDB", val)
        self.pos = i+1
        name = self._finish_node(ast.StringLiteral(t.value if t.type == TT.STRING else t.raw), i)
        self._rdb_expect(TT.SYMBOL, "=")
        equals = self._finish_node(ast.OperationClause("="), eq)
        if self.tokens[val].type != TT.STRING:
            self._field_error("Expected a quoted annotation value in DFM RDB")
        self.pos = val+1
        value = self._finish_node(ast.StringLiteral(self.tokens[val].value), val)
        self._rdb_expect(TT.SYMBOL, "]")
        return self._finish_node(ast.BracketExpr([name, equals, value]), a)

    def _rdb_clause(self, key, mode):
        i = self.pos
        _, shape, tail, _ = RDB_OPTIONS[key]
        self.pos += 1
        keys, args = [key], []
        if tail:
            self._rdb_expect(TT.IDENT, tail)
            keys.append(tail)
        j = self._next_non_newline_index()
        if shape == "nodal":
            if ((self.tokens[j].value == "ALL" and self.tokens[self._next_non_newline_index(j+1)].value != "CELLS"
                 and self._take_field_token(TT.IDENT, "ALL"))
                    or self._take_field_token(TT.IDENT, "OTHER")):
                keys.append(self.tokens[self.pos-1].value)
        elif shape == "maximum":
            if self._take_field_token(TT.IDENT, "ALL") or mode == "F" and self._take_field_token(TT.IDENT, "NULL"):
                keys.append(self.tokens[self.pos-1].value)
            else:
                t = self.tokens[j]
                if (not self._can_start_expression_token(t) or t.type == TT.STRING or self._field_definition(j)
                        or self._rdb_key(j) or t.value == "NULL" or j != self.pos and self._field_starts_statement(j)):
                    self._field_error("Expected a maximum count in DFM RDB")
                self.pos = j
                args.append(self._parse_expression(35, context="scalar"))
        elif shape == "annotation":
            args.append(self._rdb_annotation())
        elif shape in {"literal", "affix", "optional"}:
            value = self._rdb_text(optional=shape == "optional")
            if value is not None:
                args.append(value)
            j = self._next_non_newline_index()
            if shape == "affix" and self._take_field_token(TT.IDENT, "FILLONLY"):
                args.append(self._finish_node(ast.OperationClause("FILLONLY"), j))
        return self._finish_node(ast.DfmClause(keys, args), i)

    def _rdb_mapping(self, layer, start):
        numbers = []
        while len(numbers) < 2:
            i = self._next_non_newline_index()
            t = self.tokens[i]
            signed = t.type == TT.SYMBOL and t.value in {"+", "-"} and self.tokens[i+1].type == TT.NUMBER
            if t.type != TT.NUMBER and not signed or self._field_definition(i):
                break
            self.pos = i+1+signed
            number = self.tokens[self.pos-1].value
            numbers.append(self._finish_node(ast.NumberLiteral(-number if signed and t.value == "-" else number), i))
        return self._finish_node(ast.RdbLayerMapping(layer, *numbers), start)

    def _parse_rdb(self, start, op_name):
        if self._take_field_token(TT.IDENT, "DEF"):
            return self._parse_rdb_def(start)
        if self._take_field_token(TT.IDENT, "ASCII"):
            return self._parse_rdb_ascii(start)
        binary = self._take_field_token(TT.IDENT, "GDS") or self._take_field_token(TT.IDENT, "OASIS")
        layers = []
        if binary:
            op_name += " " + self.tokens[self.pos-1].value
        else:
            layers.append(self._rdb_layer(required=True))
        dest = self._rdb_destination(binary)
        mode = "B" if binary else "N" if dest.kind == "NULL" else "F"
        if mode == "F" and self._take_field_token(TT.IDENT, "CSG"):
            mode, op_name = "C", "DFM RDB CSG"
        return self._rdb_tail(start, op_name, mode, layers, dest)

    def _parse_rdb_ascii(self, start):
        header_end = self.pos
        try:
            return self._rdb_ascii_body(start)
        except ParseError as exc:
            if not self.strict:
                exc.recovery_end = exc.recovery_limit = self._rdb_ascii_recovery_end(header_end)
            raise

    def _rdb_ascii_recovery_end(self, i):
        while i < self.length:
            t = self.tokens[i]
            if t.type == TT.IDENT and t.value == "END":
                k = self._next_non_newline_index(i+1)
                if self.tokens[k].type == TT.IDENT and self.tokens[k].value == "FORMAT":
                    k = self._next_non_newline_index(k+1)
                    if self.tokens[k].type == TT.IDENT and self.tokens[k].value == "SPECS":
                        return self._next_non_newline_index(k+1)
            if t.type == TT.SYMBOL and t.value == "$":
                i = self._compact_field_end(i, path=True)
                continue
            if (t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT} or t.type == TT.SYMBOL and t.value == "}"
                    or self._field_definition(i)
                    or t.type == TT.IDENT and self.tokens[i-1].type == TT.NEWLINE and self._segmenter.starts_operation_at(i)):
                break
            i += 1
        return i

    def _rdb_ascii_body(self, start):
        for word in ("OUTPUT", "FILE"):
            self._rdb_expect(TT.IDENT, word)
        i = self._next_non_newline_index()
        value = self._literal_field("FORMAT", path=True)
        if not value or not isinstance(value, QuotedScalar) and value.upper() in {"TOP", "HIGHPREC"}:
            self._field_error("Expected an ASCII output filename", i)
        modifiers = [self._finish_node(ast.RdbDestination("FILE", str(value)), i)]
        seen = set()
        while True:
            i = self._next_non_newline_index()
            flag = self.tokens[i].value
            if flag not in {"TOP", "HIGHPREC"} or not self._take_field_token(TT.IDENT, flag):
                break
            if flag in seen:
                self._field_error("Duplicate ASCII output option", i)
            seen.add(flag)
            modifiers.append(self._finish_node(ast.DfmClause([flag], []), i))
        for word in ("FORMAT", "SPECS"):
            self._rdb_expect(TT.IDENT, word)
        specs = []
        while not self._take_field_token(TT.IDENT, "END"):
            specs.append(self._rdb_ascii_spec())
        if not specs:
            self._field_error("Expected an ASCII output specification", self.pos-1)
        for word in ("FORMAT", "SPECS"):
            self._rdb_expect(TT.IDENT, word)
        return ast.DRCOp("DFM RDB ASCII", specs, modifiers=modifiers, **self._loc(start))

    def _rdb_ascii_spec(self):
        start = self._next_non_newline_index()
        priority = []
        if self._take_field_token(TT.IDENT, "PRIORITY"):
            i = self._next_non_newline_index()
            if self._take_field_token(TT.IDENT, "CELLS"):
                priority = ["CELLS", "LAYERS"]
            elif self._take_field_token(TT.IDENT, "LAYERS"):
                priority = ["LAYERS", "CELLS"]
            else:
                self._field_error("Expected CELLS LAYERS or LAYERS CELLS in PRIORITY", i)
            self._rdb_expect(TT.IDENT, priority[1])
        dbu = self._take_field_token(TT.IDENT, "DBU")
        self._rdb_expect(TT.IDENT, "FORMAT")
        file = self._take_field_token(TT.IDENT, "FILE")
        i = self._next_non_newline_index()
        token = self.tokens[i]
        if file:
            if token.type != TT.STRING or not token.value or len(token.raw) < 2 or token.raw[-1] != token.raw[0]:
                self._field_error("Expected a quoted ASCII format filename", i)
        elif token.type != TT.FORMAT_TEXT or not valid_opening_line(token.raw):
            self._field_error("Expected an inline format with [ at the end of its line", i)
        self.pos = i+1
        template = self._finish_node(ast.RdbAsciiTemplate("FILE" if file else "INLINE", token.value), i)
        layers = []
        while True:
            i = self._next_non_newline_index()
            t = self.tokens[i]
            if t.type == TT.SYMBOL and t.value == ";":
                if self.source_text[t.offset-1] not in " \t\f\r\n":
                    self._field_error("Expected whitespace before ASCII output semicolon", i)
                self.pos = i+1
                break
            if t.type == TT.IDENT and t.value in {"END", "FORMAT", "DBU", "PRIORITY"}:
                self._field_error("Expected a semicolon after an ASCII output specification", i)
            layers.append(self._rdb_layer(required=True))
        return self._finish_node(ast.RdbAsciiSpec(priority, dbu, template, layers), start)

    def _rdb_tail(self, start, op_name, mode, layers, dest):
        binary = mode == "B"
        clauses, seen = [dest], set()
        while True:
            i = self._next_non_newline_index()
            if (binary and len(clauses) == 1 and self.tokens[i].type == TT.PREPROCESSOR
                    and self.tokens[i].value in _CONDITIONAL and self._rdb_conditional_rows(i, not layers)):
                self.pos = i
                layers.append(self._finish_node(self._parse_ifdef("rdb_rows"), i))
                continue
            key = self._rdb_key(i)
            if self.tokens[i].type == TT.IDENT and self.tokens[i].value == "CSG" and not self._field_definition(i):
                self._field_error("CSG must immediately follow a filename in DFM RDB")
            if key:
                modes, _, _, slot = RDB_OPTIONS[key]
                if mode not in modes:
                    self._field_error(f"Unexpected {key} in this DFM RDB form")
                if slot and slot in seen:
                    self._field_error("Conflicting or duplicate DFM RDB option")
                seen.add(slot)
                self.pos = i
                clauses.append(self._rdb_clause(key, mode))
            elif len(clauses) == 1:
                layer = self._rdb_layer(required=binary and not layers)
                if layer is None:
                    break
                layers.append(self._rdb_mapping(layer, i) if binary else layer)
            else:
                break
        if binary and not layers:
            self._field_error("Expected an input layer in DFM RDB")
        return ast.DRCOp(op_name, layers, modifiers=clauses, **self._loc(start))
