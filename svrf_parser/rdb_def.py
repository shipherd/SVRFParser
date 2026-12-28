"""DEF backannotation syntax. Only the header and mapping inputs name SVRF layers."""

from . import ast
from .clause_fields import ClauseFieldParserMixin
from .exceptions import ParseError
from .tokens import TokenType as TT


# Also generates the C option dispatch and closed vocabularies.
DEF_OPTIONS = {
    "LAYERMAP": ("map", ""), "ANNOTATEOBJECT": ("flags", "ALL FILLS BLOCKAGES NETS SPECIALNETS VIAS"),
    "ANNOTATECUTSIZE": ("choice", "NO YES"), "COMPONENTMASKSHIFT": ("names", ""),
    "COMPONENTS": ("components", ""), "DEFMODE": ("choice", "ENH FULL ECO"),
    "DETECTARRAYVIAS": ("choice", "NO YES"), "ARRAYVIASPACING": ("spacing", ""),
    "DIEAREA": ("area", "ENH DEF NONE"), "VIAAUTOFIX": ("fix", "FIX IGNORE AS_NET"),
    "INCOMPLETEVIAMODE": ("fix", "FIX IGNORE AS_NET"), "INPUTDEF": ("literal", ""),
    "INPUTLEF": ("literal", ""), "NETPROPERTYNAME": ("literal", ""),
    "NEWNETMODE": ("nets", "IGNORE NETS SPECIALNETS"), "NETMODE": ("nets", "IGNORE NETS SPECIALNETS"),
    "OUTPUTDEFPRECISION": ("number", ""), "OUTPUTLEF": ("literal", ""), "OUTPUTLEFPRECISION": ("number", ""),
    "RDBPATH": ("literal", ""), "SUMMARYREPORT": ("literal", ""), "VIAMODE": ("choice", "DEF LEF NEWLEF"),
    "VIANAMEPREFIX": ("literal", ""), "VIASTACK": ("stack", ""), "WIRINGMODE": ("wiring", ""),
    "SPECIALNETATTRIBUTES": ("shapes", ""),
}
DEF_GROUPS = {
    "objects": "NET:ROUTING NET:VIA_BOT NET:VIA_CUT NET:VIA_TOP FILL FILL:VIA_BOT FILL:VIA_CUT FILL:VIA_TOP "
               "FILLOPC FILLOPC:VIA_BOT FILLOPC:VIA_CUT FILLOPC:VIA_TOP BLOCKAGE",
    "orientation": "N S E W FN FS FE FW", "placement": "FIXED COVER PLACED UNPLACED",
    "component_tail": "CELLNAME PREFIX MASKSHIFT", "net_types": "SIGNAL ANALOG CLOCK GROUND POWER RESET SCAN TIEOFF",
    "shapes": "RING PADRING BLOCKRING STRIPE FOLLOWPIN IOWIRE COREWIRE BLOCKWIRE BLOCKAGEWIRE FILLWIRE FILLWIREOPC DRCFILL",
    "wiring": "COVER FIXED ROUTED NOSHIELD SHIELD NONE",
}
_GROUPS = {k: frozenset(v.split()) for k, v in DEF_GROUPS.items()}
_CHOICES = {k: frozenset(v.split()) for k, (_, v) in DEF_OPTIONS.items()}
_RESERVED = DEF_OPTIONS.keys() | _GROUPS["component_tail"] | {"VIAPREFIX"}


def def_fields(clause):
    """Yield leaves with their semantic role, independent of clause ordering."""
    if isinstance(clause, ast.RdbDefLayerMap):
        yield clause.output, "literal"
        if clause.mask is not None:
            yield clause.mask, "literal"
        yield clause.layer, "layer"
        return
    head = clause.keywords[0]
    for i, arg in enumerate(clause.arguments):
        if isinstance(arg, ast.DfmClause):
            yield from def_fields(arg)
        elif isinstance(arg, ast.RdbDefPoint):
            for coordinate in (arg.x, arg.y):
                yield coordinate, "literal" if isinstance(coordinate, ast.OperationClause) else "scalar"
        elif head == "COMPONENTS":
            yield arg, "layer"
        elif head in {"OUTPUTDEFPRECISION", "OUTPUTLEFPRECISION", "INCOMPLETEVIAMODE", "VIAAUTOFIX"} or (
                head == "ARRAYVIASPACING" and i == 1):
            yield arg, "scalar"
        else:
            yield arg, "literal"


class RdbDefParserMixin(ClauseFieldParserMixin):
    def _def_word(self, words, required=False):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if t.type == TT.IDENT and t.value in words and not self._field_definition(i):
            self.pos = i+1
            return t.value
        if required:
            self._field_error("Expected a DEF option value", i)
        return None

    def _def_boundary(self, i):
        t = self.tokens[i]
        return (t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT} or t.type == TT.SYMBOL and t.value in {"}", "]", ")"}
                or self._field_definition(i) or t.type == TT.IDENT and self._field_starts_statement(i))

    def _def_name(self, *, layer=False, required=True):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        reserved = t.type == TT.IDENT and t.value in _RESERVED and self._compact_field_end(i, path=True) == i+1
        if not reserved and not self._field_definition(i):
            if t.type == TT.STRING and (not t.value or len(t.raw) < 2 or t.raw[0] != t.raw[-1]):
                self._field_error("Expected a nonempty quoted DEF field", i)
            if layer:
                if t.type in {TT.IDENT, TT.NUMBER, TT.STRING} and not self._def_boundary(i):
                    self.pos = i
                    if t.type == TT.STRING:
                        self._advance()
                        return self._finish_node(ast.StringLiteral(t.value), i)
                    return self._finish_node(ast.LayerRef(self._parse_name()), i)
            elif (required or t.type != TT.IDENT or self._compact_field_end(i, path=True) > i+1
                  or not (self._starts_line_statement_at(i) or self._segmenter.starts_operation_at(i))):
                # Infix-only SVRF words (e.g. CUT) are valid LEF names, even after a newline.
                if (i != self.pos and t.type == TT.IDENT and not self._starts_line_statement_at(i)
                        and not self._segmenter.starts_operation_at(i)):
                    self.pos = i
                value = self._literal_field(path=True)
                if value:
                    return self._finish_node(ast.StringLiteral(str(value)), i)
        if required:
            self._field_error("Expected a DEF input layer" if layer else "Expected a DEF literal field", i)
        return None

    def _def_scalar(self, *, star=False):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if star and self._take_field_token(TT.SYMBOL, "*"):
            return self._finish_node(ast.OperationClause("*"), i)
        j = i
        if t.type == TT.SYMBOL and t.value in {"+", "-"}:
            j = self._next_non_newline_index(i+1)
        if self.tokens[j].type == TT.NUMBER:
            self.pos = j+1
            val = self.tokens[j].value
            return self._finish_node(ast.NumberLiteral(-val if t.value == "-" else val), i)
        if t.type == TT.IDENT and t.value not in _RESERVED and not self._def_boundary(i):
            self.pos = i
            return self._finish_node(ast.LayerRef(self._parse_name()), i)
        self._field_error("Expected a DEF numeric field", i)

    def _def_digits(self):
        i = self._next_non_newline_index()
        t = self.tokens[i]
        if t.type != TT.NUMBER or not t.raw.isascii() or not t.raw.isdigit():
            self._field_error("Expected decimal mask digits", i)
        self.pos = i+1
        return self._finish_node(ast.OperationClause(t.raw), i)

    def _def_map(self, start):
        output = self._def_name()
        i = self._next_non_newline_index()
        obj = self._def_word({"NET", "FILL", "FILLOPC", "BLOCKAGE"}, required=True)
        mask = None
        if self._take_field_token(TT.SYMBOL, ":"):
            role = self._def_word({"ROUTING", "VIA_BOT", "VIA_CUT", "VIA_TOP"})
            if role:
                obj += ":" + role
                if self._take_field_token(TT.SYMBOL, ":"):
                    mask = self._def_digits()
            else:
                mask = self._def_digits()
        if obj not in _GROUPS["objects"]:
            self._field_error("Invalid DEF layer-map object type", i)
        layer = self._def_name(layer=True)
        return self._finish_node(ast.RdbDefLayerMap(output, obj, mask, layer), start)

    def _def_clause(self, start, key):
        shape, _ = DEF_OPTIONS[key]
        if shape == "map":
            return self._def_map(start)
        keys, args = [key], []
        if shape in {"choice", "fix", "nets"}:
            keys.append(self._def_word(_CHOICES[key], required=True))
        if shape == "literal":
            args.append(self._def_name())
        elif shape == "number":
            args.append(self._def_scalar())
        elif shape == "spacing":
            args.extend((self._def_name(), self._def_scalar()))
        elif shape == "fix" and keys[1] == "FIX":
            i = self._next_non_newline_index()
            t = self.tokens[i]
            if (t.type == TT.NUMBER or t.type == TT.SYMBOL and t.value in {"+", "-"}
                    or t.type == TT.IDENT and t.value not in _RESERVED and not self._def_boundary(i)):
                args.extend((self._def_scalar(), self._def_scalar()))
        elif shape in {"nets", "flags", "shapes"}:
            if shape == "shapes":
                keys.append(self._def_word({"SHAPE"}, required=True))
            group = _CHOICES[key] if shape == "flags" else _GROUPS["net_types" if shape == "nets" else "shapes"]
            if shape == "shapes":
                keys.append(self._def_word(group, required=True))
            while word := self._def_word(group):
                keys.append(word)
        elif shape == "area":
            if word := self._def_word(_CHOICES[key]):
                keys.append(word)
            else:
                while True:
                    i = self._next_non_newline_index()
                    if not self._take_field_token(TT.SYMBOL, "("):
                        break
                    x, y = self._def_scalar(star=True), self._def_scalar(star=True)
                    if not self._take_field_token(TT.SYMBOL, ")"):
                        self._field_error("Expected ) after DEF coordinate pair")
                    args.append(self._finish_node(ast.RdbDefPoint(x, y), i))
                if len(args) < 2:
                    self._field_error("Expected at least two DEF coordinate pairs")
        elif shape == "stack":
            args.extend(self._def_name() for _ in range(3))
            i = self._next_non_newline_index()
            if self._def_word({"VIAPREFIX"}):
                args.append(self._finish_node(ast.DfmClause(["VIAPREFIX"], [self._def_name()]), i))
        elif shape in {"names", "components"}:
            if shape == "components":
                for group in ("orientation", "placement"):
                    if word := self._def_word(_GROUPS[group]):
                        keys.append(word)
            args.append(self._def_name(layer=shape == "components"))
            while value := self._def_name(layer=shape == "components", required=False):
                args.append(value)
            if shape == "components":
                while True:
                    i = self._next_non_newline_index()
                    tail = self._def_word(_GROUPS["component_tail"])
                    if tail is None:
                        break
                    val = self._def_digits() if tail == "MASKSHIFT" else self._def_name()
                    args.append(self._finish_node(ast.DfmClause([tail], [val]), i))
        elif shape == "wiring":
            while True:
                i = self._next_non_newline_index()
                word = self._def_word(_GROUPS["wiring"], required=not args)
                if word is None:
                    break
                if word == "SHIELD" and self.tokens[self._next_non_newline_index()].type != TT.STRING:
                    self._field_error("Expected a quoted shield net name")
                fields = [self._def_name()] if word == "SHIELD" else []
                args.append(self._finish_node(ast.DfmClause([word], fields), i))
        return self._finish_node(ast.DfmClause(keys, args), start)

    def _def_recovery_statement(self, i):
        word = self.tokens[i].value
        # A wrapped NET:... object or an infix-only LEF name (e.g. Cut)
        # belongs to the broken operation, not a new statement.
        if word == "NET":
            following = self.tokens[self._next_non_newline_index(i+1)]
            if following.type == TT.SYMBOL and following.value == ":":
                return False
        config = self._segmenter.config
        if word in config.expression_operator_words and word not in config.expression_prefix_words:
            return False
        return self._field_starts_statement(i)

    def _parse_rdb_def(self, start):
        try:
            return self._def_body(start)
        except ParseError as exc:
            if not self.strict:
                i = self.pos
                first = self._next_non_newline_index(i)
                while i < self.length:
                    t = self.tokens[i]
                    if t.type == TT.SYMBOL and t.value == "$":
                        i = self._compact_field_end(i, path=True)
                        continue
                    if (t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT} or t.type == TT.SYMBOL and t.value == "}"
                            or self._field_definition(i) or t.type == TT.IDENT and t.value not in _RESERVED and
                            (i == first or self.tokens[i-1].type == TT.NEWLINE) and self._def_recovery_statement(i)):
                        break
                    i += 1
                exc.recovery_end = exc.recovery_limit = i
            raise

    def _def_body(self, start):
        i = self._next_non_newline_index()
        filename = self._def_name()
        clauses = [self._finish_node(ast.RdbDestination("FILE", filename.value), i)]
        layers = [self._def_name(layer=True)]
        while layer := self._def_name(layer=True, required=False):
            layers.append(layer)
        while True:
            i = self._next_non_newline_index()
            key = self._def_word(DEF_OPTIONS)
            if key is None:
                t = self.tokens[i]
                # A suboption on its own line still needs its parent clause,
                # but the same word may name the first layer of an infix operation.
                orphan = t.type == TT.IDENT and t.value in _RESERVED and not self._segmenter.starts_infix_line(i)
                if (i == self.pos or orphan) and not self._def_boundary(i):
                    self._field_error("Unexpected field in DFM RDB DEF", i)
                break
            clauses.append(self._def_clause(i, key))
        return ast.DRCOp("DFM RDB DEF", layers, modifiers=clauses, **self._loc(start))
