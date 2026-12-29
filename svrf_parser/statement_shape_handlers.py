"""Statement-shape parsing handlers for the live parser path."""

from __future__ import annotations

from . import ast, layer_map, trace_property
from .measurement_fields import head
from .clause_cst import DelimitedGroupClause, ModifierClause, OperandClause
from .cst_builder import build_statement_clause_cst
from .exceptions import ParseError
from .include_syntax import EMBEDDED_INCLUDE_HEADS
from .name_syntax import NAME_PART_TYPES, ascii_name_key, spelled_name
from .density import macro_shape as density_macro_shape
from .modifiers import QuotedScalar
from .normalizer import normalize_statement_clause_cst
from .statement_shape import STATEMENT_SHAPE_REGISTRY
from .statement_block_handlers import StatementBlockParserMixin
from .tokens import TokenType

TT = TokenType


class StatementShapeParserMixin(StatementBlockParserMixin):
    """Concrete statement-family shape handlers."""

    def _parse_include_statement(self):
        return self._parse_statement_shape("include")

    def _parse_connect_statement(self):
        return self._parse_statement_shape("connect")

    def _parse_sconnect_statement(self):
        return self._parse_statement_shape("sconnect")

    def _parse_statement_shape(self, shape_name):
        shape = STATEMENT_SHAPE_REGISTRY.get(shape_name)
        if shape is None:
            token = self._cur()
            raise ParseError(
                f"Unknown statement shape {shape_name!r}",
                token.line,
                token.col,
                token,
            )
        return getattr(self, f"_parse_statement_shape_{shape.family}")(shape)

    def _try_normalize_active_statement_clause_cst(self, *parse_kinds, validator=None):
        clause_cst = self._active_statement_clause_cst(*parse_kinds)
        if clause_cst is None:
            return None
        if validator is not None and not validator(clause_cst):
            return None
        try:
            normalized = normalize_statement_clause_cst(clause_cst)
        except ValueError:
            return None
        self.pos = clause_cst.end
        return normalized

    def _active_statement_clause_cst(self, *parse_kinds):
        statement_cst = self._statement_cst_at_current()
        if statement_cst is None:
            return None
        clause_cst = self._segmenter.statement_clause_cst(statement_cst.start, statement_cst.mode)
        if clause_cst is None:
            return None
        if parse_kinds and clause_cst.parse_kind not in set(parse_kinds):
            return None
        return clause_cst

    def _can_normalize_directive_clause_cst(self, clause_cst):
        for clause in clause_cst.body_clauses:
            if isinstance(clause, DelimitedGroupClause) and clause.open_symbol != "[":
                return False
        return True

    def _parse_statement_scalar_arguments(self, *, allow_same_line_statement=True):
        arguments = []
        while not self._at_statement_limit("top", allow_same_line_statement=allow_same_line_statement):
            arguments.append(self._parse_scalar_argument())
        return arguments

    def _parse_statement_shape_include(self, shape):
        del shape
        return self._parse_include(embedded=False)

    def _parse_fixed_specification(self):
        start, words = self._consume_head_from_statement_cst()
        args = []
        while True:
            if self._at(TT.NEWLINE):
                idx = self._next_non_newline_index(self.pos)
                if (not self._can_start_expression_token(self.tokens[idx])
                        or self._segmenter.starts_line_statement_at(idx) or self._segmenter.starts_operation_at(idx)
                        or (words == ["SNAP", "OFFGRID"] and args)):
                    break
                self.pos = idx
            if self._at_statement_boundary("top", allow_same_line_statement=True):
                break
            args.append(self._parse_signed_scalar_argument())
        return ast.Directive(keywords=words, arguments=args, **self._loc(start))

    def _parse_signed_scalar_argument(self):
        if self._at_symbol("-") or self._at_symbol("+"):
            value = self._parse_expression(50, context="scalar")
            return value.value if isinstance(value, ast.NumberLiteral) else value
        return self._parse_scalar_argument()

    def _at_device_netlist_option(self):
        return self._at(TT.IDENT, "NETLIST") and self._peek().type == TT.IDENT and self._peek().value in {"ELEMENT", "MODEL"}

    def _parse_statement_shape_layer(self, shape):
        del shape
        start, keywords = self._consume_head_from_statement_cst(("LAYER",))
        if keywords is None:
            start = self._expect(TT.IDENT, "LAYER")
        i = self._next_non_newline_index()
        if head(self, i, {"MAP"}):
            return layer_map.parse(self, start, i)
        if (self.tokens[i].type not in NAME_PART_TYPES or self._field_definition(i)
                or i != self.pos and self._field_starts_statement(i)):
            self._field_error("Expected an original layer name", i)
        self.pos = i
        name = self._parse_name()
        if self.tokens[i].type == TT.STRING and self.pos == i + 1:
            name = QuotedScalar(name)
        node = ast.LayerDef(name=name, **self._loc(start))
        while True:
            i = self._next_non_newline_index()
            t = self.tokens[i]
            if self._field_definition(i) or i != self.pos and self._segmenter.starts_infix_line(i):
                break
            signed = t.raw in {"+", "-"}
            if signed:
                j = self._next_non_newline_index(i + 1)
                if self.tokens[j].type != TT.NUMBER or self._field_definition(j):
                    self._field_error("Expected an integer after the layer number sign", i)
                self.pos = j + 1
                value = self.tokens[j].value * (-1 if t.raw == "-" else 1)
            elif t.type in NAME_PART_TYPES:
                sep = self.tokens[self._next_non_newline_index(i + 1)].raw in {":", "::"}
                if i != self.pos:
                    end = self._segmenter.scan_name_end(i)
                    if end is not None and self.tokens[end].raw in {"?", "*", "/", "==", "!=", "<", ">", "<=", ">="}:
                        break
                if t.type == TT.IDENT and not sep and self._field_starts_statement(i):
                    break
                self.pos = i
                value = self._parse_name() if sep else self._parse_scalar_argument()
            elif t.raw in {"(", "["} and (i == self.pos or not node.numbers):
                self._field_error("Expected an original layer number or name", i)
            else:
                break
            if type(value) is not int or not 0 <= value <= 1048575:
                site = ast.LayerRef(value) if isinstance(value, str) else ast.NumberLiteral(value)
                if node._member_sites is None:
                    node._member_sites = {}
                node._member_sites[len(node.numbers)] = self._finish_node(site, i)
            node.numbers.append(value)
        return node

    def _parse_statement_shape_named_scalar_list(self, shape):
        if shape.name != "group":
            token = self._cur()
            raise ParseError(
                f"Unsupported named-scalar-list statement shape {shape.name!r}",
                token.line,
                token.col,
                token,
            )
        statement = self._statement_cst_at_current() or self._segmenter.statement_cst(self.pos, "top")
        clauses = build_statement_clause_cst(self.tokens, statement)
        if not clauses.body_clauses:
            t = self.tokens[self.pos]
            raise ParseError("GROUP requires a name", t.line, t.col, t,
                             recovery_end=clauses.end, recovery_limit=clauses.end)
        node = normalize_statement_clause_cst(clauses)
        fields = clauses.body_clauses[0]
        node._field_sites = tuple(self._finish_node(ast.StringLiteral(value), a, b)
                                  for value, (a, b) in zip(fields.values, fields.value_spans))
        self.pos = clauses.end
        return node

    def _parse_statement_shape_scalar_directive(self, shape):
        del shape
        prefix = (self._cur().value,) if self._cur().type == TT.IDENT else None
        start, keywords = self._consume_head_from_statement_cst(prefix)
        if keywords is None:
            start = self._expect(TT.IDENT)
            keywords = [start.value]
        args = self._parse_statement_scalar_arguments(allow_same_line_statement=True)
        return ast.Directive(keywords=keywords, arguments=args, **self._loc(start))

    def _parse_statement_shape_connect(self, _shape):
        statement = self._statement_cst_at_current() or self._segmenter.statement_cst(self.pos, "top")
        clauses = build_statement_clause_cst(self.tokens, statement)
        node = normalize_statement_clause_cst(clauses)
        sites = []
        for clause in clauses.body_clauses:
            if isinstance(clause, OperandClause):
                sites.extend(self._finish_node(ast.LayerRef(name), first, end)
                             for name, (first, end) in zip(clause.values, clause.value_spans))
            elif isinstance(clause, ModifierClause) and clause.values[0] == "BY":
                first = self._segmenter.next_non_newline_index(clause.start+1)
                node._via_index = len(sites)
                node._via_site = self._finish_node(ast.LayerRef(node.via_layer), first, clause.end)
        node._layer_sites = tuple(sites)
        self.pos = clauses.end
        return node

    def _parse_statement_shape_device(self, shape):
        del shape
        start, keywords = self._consume_head_from_statement_cst(("DEVICE",))
        if keywords is None:
            start = self._expect(TT.IDENT, "DEVICE")
        device_type = None
        device_name = None
        seed_layer = ""
        pins = []
        aux_layers = []
        cmacro = None
        cmacro_args, cmacro_sites = [], []
        layer_sites = {}
        netlist_options = []
        connection_mode = text_model_layer = None
        text_property_layers = []
        swap_lists = []
        signature = template = None

        def option_at(i):
            words = tuple(t.value if t.type == TT.IDENT else None for t in self.tokens[i:i+3])
            return (words[:1] in {("TEMPLATE",), ("SIGNATURE",)}
                    or words[:2] in {("BY", "NET"), ("BY", "SHAPE"), ("NETLIST", "MODEL"), ("NETLIST", "ELEMENT")}
                    or words in {("TEXT", "MODEL", "LAYER"), ("TEXT", "PROPERTY", "LAYER")})

        def layer(field, index=0):
            i = self.pos
            name = self._device_layer_name() if field == "aux_layers" else self._parse_name()
            layer_sites[field, index] = self._finish_node(ast.LayerRef(name), i)
            return name

        def layer_list(field, base=0):
            layers = [layer(field, base)]
            while (self._cur().type in (TT.IDENT, TT.STRING) and not option_at(self.pos)
                   and not self._at_ident("CMACRO") and not self._at_statement_boundary("top", allow_same_line_statement=True)):
                layers.append(layer(field, base + len(layers)))
            return layers

        def swap_pins(close):
            pins = [self._parse_name(), self._parse_name()]
            while not self._match(TT.SYMBOL, close):
                pins.append(self._parse_name())
            return pins

        if self._cur().type in (TT.IDENT, TT.STRING):
            element = self._parse_name()
            if self._match(TT.SYMBOL, "("):
                device_type = element
                device_name = self._parse_name()
                self._expect(TT.SYMBOL, ")")
            else:
                device_name = element

        if self._cur().type in (TT.IDENT, TT.STRING):
            seed_layer = layer("seed_layer")

        while True:
            if self._at(TT.NEWLINE):
                i = self._next_non_newline_index(self.pos)
                if self.tokens[i].raw != "<" and not option_at(i) and not self._device_macro_swap_at(i, cmacro is not None):
                    break
                self.pos = i
            if self._macro_definition_boundary(self.pos):
                break
            if option_at(self.pos) and self._match(TT.IDENT, "BY"):
                connection_mode = self._advance().value
                continue
            if option_at(self.pos) and self._match(TT.IDENT, "TEXT"):
                model = self._advance().value == "MODEL"
                self._expect(TT.IDENT, "LAYER")
                if model:
                    text_model_layer = layer("text_model_layer")
                else:
                    text_property_layers.extend(layer_list("text_property_layers", len(text_property_layers)))
                continue
            if self._match(TT.IDENT, "TEMPLATE"):
                template = self._parse_name(preserve_case=True)
                continue
            if self._match(TT.IDENT, "SIGNATURE"):
                value = None if self._match(TT.SYMBOL, "?") else self._expect(TT.STRING).value
                signature = (value, layer_list("signature"))
                continue
            if self._match(TT.SYMBOL, "("):
                if self._at_symbol("["):
                    group = []
                    while self._match(TT.SYMBOL, "["):
                        group.append(swap_pins("]"))
                    self._expect(TT.SYMBOL, ")")
                    swap_lists.append(group)
                else:
                    swap_lists.append(swap_pins(")"))
                continue
            if self._at_device_netlist_option():
                self._advance()
                kind = self._advance().value
                netlist_options.append((kind, self._parse_name(preserve_case=True)))
                continue
            if self._cur().type == TT.IDENT and self._cur().value == "CMACRO":
                if cmacro is not None:
                    break
                self._advance()
                cmacro = self._parse_macro_callee()
                arity = self._macro_signatures.get(ascii_name_key(cmacro), (None, None))[0]
                while True:
                    if self._at(TT.NEWLINE):
                        if arity is None or len(cmacro_args) >= arity:
                            break
                        i = self._macro_newline_field(self.pos)
                        if i is None or option_at(i) or self._device_macro_swap_at(i, True):
                            break
                        self.pos = i
                    if (self._cur().raw in {"[", "<"} or option_at(self.pos) or self._at_statement_boundary("top", allow_same_line_statement=True)
                            or self._macro_definition_boundary(self.pos)):
                        break
                    if self._at_symbol("(") and (self._peek().value == "[" or arity is not None and len(cmacro_args) >= arity):
                        break  # A DEVICE pin swap list, not a macro argument.
                    a = self.pos
                    if self._cur().type in NAME_PART_TYPES or self._cur().value in ("(", "-", "+", "!", "~"):
                        arg = site = self._parse_macro_argument()
                        if isinstance(arg, ast.LayerRef):
                            arg = arg.name
                        elif isinstance(arg, ast.StringLiteral):
                            arg = spelled_name(self.tokens, a, self.pos, arg.value)
                        elif isinstance(arg, ast.NumberLiteral):
                            arg = arg.value
                    else:
                        arg = self._parse_signed_scalar_argument()
                        site = self._finish_node(ast.StringLiteral(str(arg)), a)
                    cmacro_args.append(arg)
                    cmacro_sites.append(site)
                continue
            if self._at_statement_boundary("top", allow_same_line_statement=True):
                break
            if self._at_symbol("<"):
                aux_layers.append(layer("aux_layers", len(aux_layers)))
                continue
            if self._cur().type in (TT.IDENT, TT.STRING):
                pin_name = layer("pins", len(pins))
                role = None
                end_role = self._segmenter.scan_name_end(self.pos+1) if self._at_symbol("(") else None
                if end_role is not None and end_role < self.length and self.tokens[end_role].value == ")":
                    self._advance()
                    role = self._parse_name()
                    self._skip_newlines()
                    self._expect(TT.SYMBOL, ")")
                pins.append((pin_name, role))
                continue
            break

        device = ast.Device(
            device_type=device_type,
            device_name=device_name,
            seed_layer=seed_layer,
            pins=pins,
            aux_layers=aux_layers,
            cmacro=cmacro,
            cmacro_args=cmacro_args,
            netlist_options=netlist_options,
            connection_mode=connection_mode,
            text_model_layer=text_model_layer,
            text_property_layers=text_property_layers,
            swap_lists=swap_lists, signature=signature, template=template,
            **self._loc(start),
        )
        device._cmacro_sites = tuple(cmacro_sites)
        device._layer_sites = layer_sites
        self._device_property_tail(device)
        return device

    def _device_macro_swap_at(self, i, has_macro):
        return (has_macro and self.tokens[i].raw == "("
                and self.tokens[i+1].raw == "[")

    def _parse_statement_shape_dmacro(self, shape):
        del shape
        start, keywords = self._consume_head_from_statement_cst(("DMACRO",))
        if keywords is None:
            start = self._expect(TT.IDENT, "DMACRO")
        name = self._parse_macro_name()
        params = []
        while self._cur().type in (TT.IDENT, TT.STRING, TT.NUMBER):
            params.append(self._parse_macro_name())
        self._skip_newlines()
        self._expect(TT.SYMBOL, "{", "Expected '{' to start DMACRO body")
        body = self._parse_sequence(mode="macro", stop_symbols={"}"})
        self._expect(TT.SYMBOL, "}")
        # Failed declarations do not supply a signature for a later call.
        key = ascii_name_key(name)
        arity, shape = len(params), density_macro_shape(body, self._macro_signatures)
        prior_arity, prior_shape = self._macro_signatures.get(key, (arity, shape))
        self._macro_signatures[key] = (arity if prior_arity == arity else None, shape if prior_shape == shape else None)
        return ast.DMacro(name=name, params=params, body=body, **self._loc(start))

    def _parse_statement_shape_macro_call(self, shape):
        del shape
        return self._parse_macro_invocation(inline=False)

    def _parse_macro_name(self):
        start = self.pos
        name = self._parse_name()
        return spelled_name(self.tokens, start, self.pos, name)

    def _macro_definition_boundary(self, i):
        end = self._segmenter.scan_name_end(i)
        return (end is not None and self.tokens[self._next_non_newline_index(end)].raw == "="
                or self._segmenter.starts_rule_check_at(i, "top"))

    def _macro_newline_field(self, start, *, name_only=False, stop_words=(), inline=False):
        i = self._next_non_newline_index(start)
        token = self.tokens[i]
        if token.type in NAME_PART_TYPES:
            if (self._macro_definition_boundary(i)
                    or self._field_starts_statement(i)
                    or token.type == TT.IDENT and (token.value in stop_words or token.value == "IF")
                    or not inline and self._segmenter.starts_infix_line(i)):
                return None
            return i
        if not name_only and token.type == TT.SYMBOL:
            if token.value == "(" or token.value in {"+", "-"} and self.tokens[i+1].type == TT.NUMBER:
                return i
        return None

    def _macro_callee_at(self, start):
        if self.tokens[start].type == TT.NEWLINE:
            return self._macro_newline_field(start, name_only=True)
        return start if self.tokens[start].type in NAME_PART_TYPES else None

    def _parse_macro_callee(self):
        i = self._macro_callee_at(self.pos)
        if i is not None:
            self.pos = i
        return self._parse_macro_name()

    def _check_macro_group(self, start, message):
        # The next rule or preprocessor arm is not inside an unclosed argument.
        depth = 1
        for i in range(start+1, self.length):
            t = self.tokens[i]
            if t.type == TT.SYMBOL:
                if t.raw in {"{", "}", "[", "]", "="}:
                    break
                depth += (t.raw == "(") - (t.raw == ")")
                if not depth:
                    return
            elif (t.type in {TT.EOF, TT.PREPROCESSOR, TT.RULE_COMMENT}
                    or t.type in NAME_PART_TYPES and self._macro_definition_boundary(i)):
                break
        raise ParseError(message, t.line, t.col, t, recovery_end=i, recovery_limit=i)

    def _parse_macro_invocation(self, *, inline, stop_words=()):
        previous = self._segmenter.previous_non_newline_index(self.pos-1)
        assignment_rhs = inline and previous >= 0 and self.tokens[previous].value == "="
        start = self._advance()
        kind = start.value
        name = self._parse_macro_callee()
        arguments = []

        if kind == "FMACRO":
            i = self._next_non_newline_index()
            if self.tokens[i].type == TT.SYMBOL and self.tokens[i].raw == "(":
                self._check_macro_group(i, "Expected ')' after FMACRO arguments")
                self.pos = i
            self._expect(TT.SYMBOL, "(", "FMACRO requires a parenthesized argument list")
            self._skip_newlines()
            while not self._at(TT.EOF) and not self._at_symbol(")"):
                if self._match(TT.SYMBOL, ","):
                    self._skip_newlines()
                    continue
                arguments.append(self._parse_macro_argument(group_checked=True))
                self._skip_newlines()
            self._expect(TT.SYMBOL, ")")
        else:
            arity = self._macro_signatures.get(ascii_name_key(name), (None, None))[0]
            # The initial CST stops at a soft newline. Only the call can
            # claim more fields, and only while its signature has slots left.
            continued = self.tokens[self.pos-1].line != start.line
            while True:
                if self._at(TT.NEWLINE):
                    if arity is None or len(arguments) >= arity:
                        break
                    words = (*stop_words, "RDB", "DVPARAMS") if inline else ()
                    i = self._macro_newline_field(self.pos, stop_words=words, inline=inline)
                    if i is None:
                        break
                    self.pos, continued = i, True
                if (self._at_statement_limit("top", allow_same_line_statement=True,
                                             use_active_unit=not (inline or continued))
                        or self._macro_definition_boundary(self.pos)):
                    break
                if inline and ((len(arguments) == arity and not assignment_rhs)
                               or self._cur().type == TT.IDENT and self._cur().value in stop_words
                               or self._cur().value in (")", "]", ",", "RDB", "DVPARAMS")
                               or ((bool(arguments) if arity is None else len(arguments) >= arity)
                                   and self._led_binding_power() > 0)):
                    break
                arguments.append(self._parse_cmacro_argument())

        return ast.MacroCall(kind=kind, name=name, arguments=arguments, **self._loc(start))

    def _parse_cmacro_argument(self):
        start = self.pos
        arg = self._parse_macro_argument()
        # A compact name +/- literal is one actual. A gap starts a separate signed input.
        op = self._cur()
        if (isinstance(arg, ast.LayerRef) and op.raw in {"+", "-"}
                and self.tokens[self.pos-1].end_offset == op.offset
                and self.tokens[self.pos+1].type == TT.NUMBER and op.end_offset == self.tokens[self.pos+1].offset):
            self._advance()
            right = self._parse_macro_argument()
            expr = self._finish_node(ast.BinaryOp(op=op.raw, left=arg, right=right), start)
            return self._finish_node(ast.MacroNumericArgument(expr), start)
        return arg

    def _parse_macro_argument(self, *, group_checked=False):
        start = self.pos
        if self._match(TT.SYMBOL, "("):
            if not group_checked:
                self._check_macro_group(start, "Expected ')' after macro numeric expression")
            expr = self._parse_expression(stop_tokens={")"}, stop_on_newline=False, context="scalar")
            self._skip_newlines()
            self._expect(TT.SYMBOL, ")", "Expected ')' after macro numeric expression")
            return self._finish_node(ast.MacroNumericArgument(expr), start)
        if self._at(TT.IDENT):
            token = self._cur()
            return self._finish_node(ast.LayerRef(name=self._parse_macro_name(), **self._loc(token)), start)
        if self._at(TT.NUMBER) or self._at(TT.STRING):
            t = self._advance()
            cls = ast.NumberLiteral if t.type == TT.NUMBER else ast.StringLiteral
            return self._finish_node(cls(value=t.value), start)
        # Do not consume a following signed argument as infix arithmetic.
        return self._parse_expression(50, stop_tokens={")", ","}, stop_on_newline=True, context="scalar")

    def _parse_statement_shape_variable(self, shape):
        del shape
        start, keywords = self._consume_head_from_statement_cst(("VARIABLE",))
        if keywords is None:
            start = self._expect(TT.IDENT, "VARIABLE")
        if self._at_active_statement_end("top") and self._field_definition(self.pos):
            self._field_error("Expected a name")
        name = self._parse_name()
        values = []
        environment = False

        embedded_include = self._parse_embedded_include_continuation()
        if embedded_include is not None:
            values.append(embedded_include)
        elif self._match(TT.IDENT, "ENVIRONMENT"):
            environment = True
        else:
            while not self._at_statement_limit("top", allow_same_line_statement=True):
                if values and self._at_ident("PRECISION"):
                    break
                if self._at_ident("INCLUDE"):
                    values.append(self._parse_include(embedded=True))
                    continue
                if self._cur().type == TT.STRING and not (
                    self._peek().type == TT.SYMBOL
                    and self._peek().value in {"+", "-", "*", "/", "^", "%"}
                ):
                    token = self._advance()
                    values.append(ast.StringLiteral(value=token.value, **self._loc(token)))
                    continue
                values.append(
                    self._parse_expression(stop_on_newline=True, context="scalar")
                )
                if self._cur().type == TT.NEWLINE:
                    break

        return ast.VariableDef(
            name=name,
            values=values,
            environment=environment,
            **self._loc(start),
        )

    def _parse_statement_shape_attach(self, shape):
        del shape
        statement = self._statement_cst_at_current() or self._segmenter.statement_cst(self.pos, "top")
        clauses = build_statement_clause_cst(self.tokens, statement)
        node = normalize_statement_clause_cst(clauses)
        sites = []
        for clause in clauses.body_clauses:
            for value, (a, b) in zip(clause.values, clause.value_spans):
                t = self.tokens[a]
                if t.type == TT.NUMBER and value == t.raw and not t.raw.isdigit():
                    raise ParseError("Expected an integer ATTACH layer number", t.line, t.col, t)
                sites.append(self._finish_node(ast.LayerRef(value), a, b))
        node._layer_sites = tuple(sites)
        self.pos = clauses.end
        return node

    def _parse_statement_shape_trace_property(self, shape):
        del shape
        start, keywords = self._consume_head_from_statement_cst(("TRACE", "PROPERTY"))
        if keywords is None:
            start = self._expect(TT.IDENT, "TRACE")
            self._expect(TT.IDENT, "PROPERTY")
        cst = self._active_statement_cst()
        end = cst.end if cst is not None else trace_property.extent(self._segmenter, self.pos)
        return trace_property.parse(self, end)

    def _parse_statement_shape_directive(self, shape):
        del shape
        if self._cur().value == "TITLE":
            start = self._advance()
            args = []
            if not self._at_directive_boundary():
                if self._cur().type not in {TT.STRING, TT.IDENT, TT.NUMBER}:
                    self._field_error("Expected a title string")
                # String constants can end at the physical line boundary.
                args.append(self._parse_scalar_argument())
                if not self._at_directive_boundary() and not self._field_starts_statement(self.pos):
                    self._field_error("Expected exactly one title string")
            return ast.Directive(["TITLE"], args, **self._loc(start))
        normalized = self._try_normalize_active_statement_clause_cst(
            "directive",
            validator=self._can_normalize_directive_clause_cst,
        )
        if normalized is not None:
            self._attach_embedded_include_continuation(normalized)
            return normalized
        start, keywords = self._parse_directive_head()
        arguments = self._parse_directive_arguments()
        node = ast.Directive(keywords=keywords, arguments=arguments, **self._loc(start))
        self._attach_embedded_include_continuation(node)
        return node

    def _parse_embedded_include_continuation(self):
        index = self._next_non_newline_index()
        token = self.tokens[index]
        if token.type != TT.IDENT or token.value != "INCLUDE":
            return None
        self.pos = index
        return self._finish_node(self._parse_include(embedded=True), index)

    def _attach_embedded_include_continuation(self, node):
        if not node.arguments and tuple(node.keywords) in EMBEDDED_INCLUDE_HEADS:
            include = self._parse_embedded_include_continuation()
            if include is not None:
                node.arguments.append(include)

