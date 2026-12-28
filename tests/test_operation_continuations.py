import unittest
from itertools import product

from svrf_parser import ast, parse, parse_with_diagnostics, validate_svrf
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class StandaloneOperationTests(CrossParserChecks):
    def test_operation_head_takes_precedence_over_drc_family(self):
        setup = "LAYER TapQ 1\nLAYER WellQ 2\n"
        op = "DRC EXECUTE LUP_GROW TapQ WellQ D 1 WELL_STEP 2 RX1 3 RY1 4"
        for default, extra in (("", " DRCGRID 0.1"), ("VARIABLE DRCGRID 0.1\n", "")):
            with self.subTest(default=default):
                src = setup + default + op + extra + "\nDRC CELL NAME NO"
                self.check(src)
                tree, _ = self.trees(src)
                grow, directive = tree.statements[-2:]
                self.assertIsInstance(grow, ast.DRCOp)
                self.assertEqual(grow.op, "DRC EXECUTE LUP_GROW")
                self.assertIsInstance(directive, ast.Directive)
        self.check(setup + op, "semantic.drc.missing_modifier", op)
        self.check(setup + op + " DRCGRID", "validation.parse_error")
        self.check(setup + op + " DRCGRID 0", "semantic.drc.geometry_value", "0")


class OperationContinuationTests(unittest.TestCase):
    def checked(self, text):
        tree = parse(text, strict=True)
        printed = SvrfPrinter().emit(tree)
        self.assertEqual(tree.to_dict(False), parse(printed, strict=True).to_dict(False))
        return tree.statements

    def test_copy_list_has_no_indentation_requirement(self):
        for prefix in ("", "   "):
            with self.subTest(prefix=prefix):
                out, following = self.checked(f"X = DFM COPY A\n{prefix}B\nLAYER LAST 3")
                self.assertEqual([x.name for x in out.expression.operands], ["A", "B"])
                self.assertEqual(following.name, "LAST")

    def test_net_selections_keep_the_layer_and_literal_name_list(self):
        names = 'MiXeD Rail?Tap??0 ?gNd? "AND" "Supply Pin" 007 LVS_POWER_NAME'
        wanted = ["MiXeD", "Rail?Tap??0", "?gNd?", "AND", "Supply Pin", "007", "LVS_POWER_NAME"]
        for head in ("NET", "NOT NET"):
            for expr in (f"{head} (A OR B) {names}", f"(A OR B) {head} {names}"):
                with self.subTest(expr=expr):
                    node = self.checked("X = " + expr)[0].expression
                    self.assertEqual((node.op, node.operands[0].op), (head, "OR"))
                    self.assertTrue(all(isinstance(v, ast.StringLiteral) for v in node.operands[1:]))
                    self.assertEqual([v.value for v in node.operands[1:]], wanted)
                    self.assertEqual([v.source_text for v in node.operands[1:]], [
                        "MiXeD", "Rail?Tap??0", "?gNd?", '"AND"', '"Supply Pin"', "007", "LVS_POWER_NAME"])

    def test_net_names_do_not_resolve_as_layers(self):
        for decl in ("", 'LVS POWER NAME "pwr"\nLVS GROUND NAME "gnd"\n'):
            for head in ("NET", "NOT NET"):
                for expr in (f"{head} M LVS_POWER_NAME LVS_GROUND_NAME", f"M {head} LVS_POWER_NAME LVS_GROUND_NAME"):
                    self.assertFalse(validate_svrf("LAYER M 1\n" + decl + "X = " + expr, strict=True).errors)
        for expr in ("NET M", "M NOT NET", "NOT NET M\nAFTER = M"):
            self.assertEqual([d.code for d in validate_svrf("LAYER M 1\nX = " + expr, strict=True).errors],
                             ["semantic.drc.missing_operand"])
        self.assertEqual([d.code for d in validate_svrf("X = Missing NET SELECT_ONE_POLYGON_PER_NET", strict=True).errors],
                         ["semantic.reference.undefined"])

    def test_net_name_continuations_stop_at_independent_expressions(self):
        rule, = self.checked('R {\n X = NOT\n NET\n A\n "MiXeD"\n Other\n B NET rail\n NET C fresh\n'
                             ' NET AREA D\n ORNET A B BY NET\n AFTER = (A\n NET "rail")\n}')
        assign, infix, prefix, area, ornet, after = rule.body
        self.assertEqual([v.value for v in assign.expression.operands[1:]], ["MiXeD", "Other"])
        self.assertEqual((infix.op, infix.operands[0].name, prefix.op, prefix.operands[0].name), ("NET", "B", "NET", "C"))
        self.assertEqual((area.op, ornet.modifiers, after.expression.op), ("NET AREA", ["BY NET"], "NET"))
        first, branch, last = self.checked('X = NET A "one"\n#IFDEF F\nY = NET A "two"\n#ENDIF\nQ:R { COPY A }')
        self.assertEqual((len(first.expression.operands), branch.name, last.name), (2, "F", "Q:R"))
        minus, = self.checked('X = A NOT (NET B "rail")')
        self.assertEqual((minus.expression.op, minus.expression.right.op), ("NOT", "NET"))

    def test_net_question_mark_can_be_a_name_or_a_following_conditional(self):
        a, b, c = self.checked('X = A NET ?\nY = A NET "rail" ?\nZ = (A NET "rail" ? B : C)')
        self.assertEqual(a.expression.operands[1].value, "?")
        self.assertEqual([v.value for v in b.expression.operands[1:]], ["rail", "?"])
        self.assertEqual((c.expression.op, c.expression.left.op, c.expression.right.left.name), ("?:", "NET", "B"))

    def test_net_spans_cover_operands_when_nested_in_another_operation(self):
        for text, selection, layer in (("NET A Rail AND B", "NET A Rail", "A"),
                                       ("(A OR B) NOT NET Rail AND C", "(A OR B) NOT NET Rail", "(A OR B)"),
                                       ("group::base NET Rail NET Other", "group::base NET Rail", "group::base")):
            expr = self.checked("X = " + text)[0].expression
            child = expr.operands[0] if isinstance(expr, ast.DRCOp) else expr.left
            self.assertEqual((child.source_text, child.operands[0].source_text), (selection, layer))

    def test_delimited_infix_continuations_preserve_precedence(self):
        for word in ("AND", "OR", "INSIDE", "NOT INSIDE"):
            with self.subTest(word=word):
                one = f"X = ((A {word} B) OR C)\nNEXT = D"
                wrapped = f"X = ((A\n\n {word} B)\n OR C)\nNEXT = D"
                expected, following = self.checked(one)
                actual, after = self.checked(wrapped)
                self.assertEqual(actual.to_dict(False), expected.to_dict(False))
                self.assertEqual(after.name, following.name)
                self.assertEqual(actual.expression.left.op, word)

    def test_newline_before_independent_boolean_check_still_ends_assignment(self):
        rule, = self.checked("R {\n X = (A OR B)\n AND C D\n}")
        self.assertEqual([rule.body[0].expression.op, rule.body[1].op], ["OR", "AND"])

    def test_compound_heads_are_independent_of_internal_line_breaks(self):
        templates = ("A OR|EDGE B", "A NOT|INSIDE B", "A NOT|ENCLOSE|RECTANGLE 2 3",
                     "NOT|TOUCH|OUTSIDE|EDGE A B ENDPOINT ONLY", "A NOT|TOUCH|OUTSIDE|EDGE B ENDPOINT ONLY",
                     "A TOUCH|INSIDE|EDGE B", "A NOT|WITH|EDGE > 1 B", 'A WITH|TEXT "MiXeD"',
                     'A NOT|INSIDE|CELL "Cell_Name"', "A CONVEX|EDGE == 1", "A EXPAND|EDGE BY 2",
                     "A NET|INTERACT B > 1", "OR|EDGE A B", 'NOT|INSIDE|CELL A "MiXeD"',
                     "NOT|INSIDE A B", "NOT|INSIDE|EDGE A B", "NOT|WITH|EDGE A B", "NOT|CUT A B",
                     "A WITH|WIDTH > 2", "A NOT|COIN|INSIDE|EDGE B")
        for template, grouped in product(templates, (False, True)):
            pieces = template.split("|")
            def deck(expr):
                return "RULE_A {\n X = " + ("(" + expr + ")" if grouped else expr) + "\n NEXT = C\n COPY NEXT\n}"
            expected, = self.checked(deck(" ".join(pieces)))
            for gaps in product((" ", "\r\n // comment\r\n "), repeat=len(pieces)-1):
                expr = "".join(w + gap for w, gap in zip(pieces, gaps)) + pieces[-1]
                with self.subTest(template=template, grouped=grouped, gaps=gaps):
                    actual, = self.checked(deck(expr))
                    self.assertEqual(actual.to_dict(False), expected.to_dict(False))
                    self.assertEqual(actual.body[0].expression.source_text, "(" + expr + ")" if grouped else expr)

    def test_prefix_spatial_negation_requires_two_layers(self):
        for head in ("NOT INSIDE", "NOT OUTSIDE", "NOT CUT", "NOT ENCLOSE", "NOT INSIDE EDGE", "NOT TOUCH EDGE", "NOT WITH EDGE"):
            with self.subTest(head=head):
                rule, = self.checked(f"R {{ {head} A B }}")
                expr, = rule.body
                self.assertEqual((expr.op, expr.left.name, expr.right.name), (head, "A", "B"))
                source = "X = " + head + " A\nNEXT = A"
                with self.assertRaisesRegex(ParseError, "Expected a layer operand"):
                    parse(source, strict=True)
                tree, diagnostics = parse_with_diagnostics(source)
                self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                self.assertEqual(tree.statements[-1].name, "NEXT")

    def test_compound_lookahead_does_not_cross_a_statement_or_quoted_word(self):
        for following in ("EDGE = M", "EDGE:SECOND { COPY M }", "#IFDEF FLAG\nEDGE = M\n#ENDIF"):
            first, after = self.checked("X = A OR\n" + following)
            self.assertIsInstance(first.expression, ast.UnaryOp)
            self.assertEqual(after.name, "FLAG" if following.startswith("#") else following.split()[0])
        node, = self.checked('X = A OR\n"EDGE"')
        self.assertEqual((node.expression.op, node.expression.right.value), ("OR", "EDGE"))
        node, last = self.checked("X =\n DRC EXECUTE LUP_GROW A B D 1 WELL_STEP 1 RX1 1 RY1 1 DRCGRID 1\nNEXT = B")
        self.assertEqual((node.expression.op, last.name), ("DRC EXECUTE LUP_GROW", "NEXT"))

    def test_only_documented_edge_suffixes_own_an_operand_named_edge(self):
        for head in ("NOT CUT", "NOT ENCLOSE", "NOT INTERACT"):
            with self.subTest(head=head):
                source = f"LAYER A 1\nLAYER EDGE 2\nX = A {head} EDGE"
                expr = self.checked(source)[-1].expression
                self.assertEqual((expr.op, expr.left.name, expr.right.name), (head, "A", "EDGE"))
                self.assertFalse(validate_svrf(source, strict=True, follow_includes=False).diagnostics)
        for op in ("INSIDE", "OUTSIDE"):
            plain, = self.checked(f"X = A OR {op} EDGE B C")
            grouped, = self.checked(f"X = A OR ({op} EDGE B C)")
            self.assertEqual(plain.to_dict(False), grouped.to_dict(False))
            self.assertEqual((plain.expression.op, plain.expression.right.op), ("OR", op + " EDGE"))

    def test_region_extents_does_not_take_the_next_checks_first_layer(self):
        rule, = self.checked("R {\n EXT A < 2 ABUT < 3 SINGULAR REGION EXTENTS\n A NOT INSIDE B\n}")
        measure, selection = rule.body
        self.assertEqual(measure.modifiers, ["ABUT<3", "SINGULAR", "REGION EXTENTS"])
        self.assertEqual((selection.op, selection.left.name, selection.right.name), ("NOT INSIDE", "A", "B"))
        rule, = self.checked("R {\n X = A INTERACT B > 1 BY NET\n C NOT INSIDE B\n}")
        assign, selection = rule.body
        self.assertEqual(len(assign.expression.modifiers), 1)
        self.assertEqual((selection.op, selection.left.name), ("NOT INSIDE", "C"))

    def test_or_edge_requires_its_right_operand_after_a_newline(self):
        rule, = self.checked("R { X = (EXT A < 2 OPPOSITE) OR EDGE\n (EXT B < 1 OPPOSITE)\n COPY X }")
        assignment, following = rule.body
        node = assignment.expression
        self.assertEqual((node.op, node.left.op, node.right.op, following.op), ("OR EDGE", "EXT", "EXT", "COPY"))

    def test_geometry_operands_and_options_have_distinct_roles(self):
        rule, = self.checked("R {\n A NOT INTERACT B SINGULAR ALSO\n (A OR B) NOT ENCLOSE RECTANGLE 2 3 ORTHOGONAL ONLY\n (A CONVEX EDGE == 1)\n}")
        select, rect, corner = rule.body
        self.assertEqual(([v.name for v in select.operands], select.modifiers), (["A", "B"], ["SINGULAR", "ALSO"]))
        self.assertEqual(([n.value for n in rect.operands[1:]], [m.kind for m in rect.modifiers]),
                         ([2, 3], ["ORTHOGONAL ONLY"]))
        self.assertEqual(([c.op for c in corner.constraints], corner.modifiers), (["=="], []))

    def test_lup_grow_preserves_typed_clauses_and_default_grid(self):
        prefix = "LAYER P 1\nLAYER W 2\nVARIABLE DIST 1\n"
        head = "X = DRC EXECUTE LUP_GROW P W D DIST\n WELL_STEP 0.1 RX1 DIST*2 RY1 3"
        for label, grid, extra in (("implicit", "VARIABLE DRCGRID 0.01\n", ""),
                                   ("single", "", "\n DRCGRID 0.1"),
                                   ("double", "", "\n RX2 2 RY2 3\n DRCGRID 0.01")):
            with self.subTest(label=label):
                src = prefix + grid + head + extra + "\nNEXT = P"
                node = self.checked(src)[-2].expression
                self.assertEqual([v.name for v in node.operands], ["P", "W"])
                keys = ["D", "WELL_STEP", "RX1", "RY1"]
                self.assertEqual([k for k, _ in node.modifiers], keys + extra.split()[::2])
                self.assertEqual(node.modifiers[2][1].op, "*")
                self.assertEqual(validate_svrf(src, strict=True, follow_includes=False).errors, [])
        for extra, code in (("", "semantic.drc.missing_modifier"), (" DRCGRID 0", "semantic.drc.geometry_value"),
                            (" DRCGRID -1", "semantic.drc.geometry_value"), (" DRCGRID UNKNOWN", "semantic.reference.scalar_undefined")):
            self.assertEqual([d.code for d in validate_svrf(prefix + head + extra, strict=True, follow_includes=False).errors], [code])

    def test_lup_grow_rejects_missing_and_reordered_clauses_without_losing_next_statement(self):
        for tail in ("", "D 1 RX1 2", "D 1 WELL_STEP 2 RY1 1 RX1 2", "D 1 WELL_STEP 2 RX1 1 RY1 1 RX2 1"):
            src = "X = DRC EXECUTE LUP_GROW A B " + tail + "\nNEXT = A"
            with self.subTest(tail=tail):
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds = parse_with_diagnostics(src)
                self.assertTrue(ds)
                self.assertEqual(tree.statements[-1].name, "NEXT")

    def test_deep_literal_boolean_chain_preserves_association_and_spans(self):
        count = 200
        source = "X = " + "".join(f"(L{i} OR " for i in range(count)) + "BASE" + ")" * count
        expr = parse(source, strict=True).statements[0].expression
        for i in range(count):
            self.assertEqual((expr.op, expr.left.name, expr.left.source_text), ("OR", f"L{i}", f"L{i}"))
            self.assertEqual(source[expr.start_offset:expr.end_offset], expr.source_text)
            expr = expr.right
        self.assertEqual(expr.name, "BASE")

    def test_copy_stops_at_independent_infix_expression(self):
        rule, = self.checked("R {\n X = DFM COPY A\n B AND C\n}")
        self.assertEqual(len(rule.body[0].expression.operands), 1)
        self.assertEqual(rule.body[1].op, "AND")

    def test_copy_distinguishes_parenthesized_inputs_from_infix_checks(self):
        rule, = self.checked("R {\n X = DFM COPY A\n (B AND C)\n"
                             "(ANGLE D == 0) NOT TOUCH EDGE E\n}")
        assignment, check = rule.body
        self.assertEqual(len(assignment.expression.operands), 2)
        self.assertEqual(check.op, "NOT TOUCH EDGE")

    def test_copy_does_not_consume_a_following_dfm_rdb(self):
        rule, = self.checked('R {\nX = DFM COPY A\nDFM RDB X "out.rdb"\n}')
        assignment, rdb = rule.body
        self.assertEqual(len(assignment.expression.operands), 1)
        self.assertEqual(rdb.op, "DFM RDB")

    def test_fill_wrap_owns_inline_quoted_outputs_only(self):
        source = ('#IFDEF ENABLE\nX = DFM FILL WRAP A B output "One name" "Two" NEXT = A\n'
                  '#ELSE\nX = DFM FILL WRAP A OUTPUT "MiXeD"\n#ENDIF\nOUTPUT "standalone"')
        branch, directive = self.checked(source)
        wrapped, following = branch.then_body
        self.assertEqual([n.name for n in wrapped.expression.operands], ["A", "B"])
        self.assertEqual(wrapped.expression.modifiers, ["OUTPUT", "One name", "Two"])
        self.assertEqual((following.name, directive.keywords), ("NEXT", ["OUTPUT"]))
        self.assertEqual(branch.else_body[0].expression.modifiers, ["OUTPUT", "MiXeD"])
        original, independent = self.checked('X = DFM FILL WRAP A\nOUTPUT "outside"')
        self.assertEqual((original.expression.modifiers, independent.keywords), ([], ["OUTPUT"]))
        self.assertEqual(validate_svrf('LAYER A 1\nX = DFM FILL WRAP A OUTPUT "unknown name"',
                                      strict=True, follow_includes=False).diagnostics, [])

    def test_dp_arguments_keep_their_order_without_interpreting_option_groups(self):
        assign, = self.checked('X = DFM DP MASK0 A B (OPPOSITE 0) C (ANCHOR "a b")')
        self.assertEqual([v.name if isinstance(v, ast.LayerRef) else v.text for v in assign.expression.operands],
                         ["A", "B", "(OPPOSITE 0)", "C", '(ANCHOR "a b")'])

    def test_pathchk_optional_layer_before_port_selection(self):
        assign, = self.checked("X = PATHCHK !GROUND MET\nPORTS ALSO")
        op = assign.expression
        self.assertEqual((op.operands[0].op, op.operands[1].name, [f.kind for f in op.modifiers]), ("NOT", "MET", ["PORTS ALSO"]))

    def test_touch_edge_endpoint_option_and_stamp_group(self):
        for expr in ("A TOUCH INSIDE EDGE B", "TOUCH INSIDE EDGE A B"):
            assign, = self.checked("X = " + expr + " ENDPOINT ONLY")
            self.assertEqual(assign.expression.modifiers, ["ENDPOINT", "ONLY"])
        assign, = self.checked("X = STAMP (A INTERACT B) BY C")
        self.assertEqual((assign.expression.op, assign.expression.left.op, assign.expression.right.name), ("STAMP", "INTERACT", "C"))

    def test_ratio_owns_conditional_rdb_but_not_the_next_check(self):
        rule, = self.checked('R {\n X = NET AREA RATIO A B > 1\n'
                             '#IFDEF USE_DB\nRDB ONLY "a b.rdb"\n#ELSE\nRDB alt.rdb\n#ENDIF\nCOPY M\n}')
        assignment, following = rule.body
        op = assignment.expression
        branch, = op.modifiers
        self.assertIsInstance(branch, ast.IfDef)
        self.assertEqual(branch.then_body[0].text, 'RDB ONLY "a b.rdb"')
        self.assertEqual(branch.else_body[0].text, 'RDB alt.rdb')
        self.assertIn("#ENDIF", op.source_text)
        self.assertEqual(following.op, "COPY")

    def test_ratio_preserves_fragments_across_nested_conditionals(self):
        rule, = self.checked("R {\nNET AREA RATIO A B > 1 ACCUMULATE M\n"
                             "#IFDEF F\n#IFNDEF G\nOTHER\n#ENDIF\n#ENDIF\n"
                             "[ AREA(A) ] RDB out.rdb\n#IFDEF H\nLAY2\n#ENDIF\nLAST BY LAYER\n}")
        op, = rule.body
        self.assertEqual(op.modifiers[-4].then_body[0].then_body[0].text, "OTHER")
        self.assertEqual(op.modifiers[-3].text, "[ AREA(A) ] RDB out.rdb")
        self.assertEqual(op.modifiers[-1].text, "LAST BY LAYER")

    def test_ratio_does_not_consume_an_unrelated_conditional(self):
        rule, = self.checked("R {\nNET AREA RATIO A B > 1\n#IFDEF FLAG\nCOPY M\n#ENDIF\n}")
        self.assertIsInstance(rule.body[1], ast.IfDef)
        self.assertEqual(rule.body[0].modifiers, [])
        rule, = self.checked('R {\nNET AREA RATIO A B > 1 ACCUMULATE M\n#IFDEF FLAG\nNET A "VDD"\n#ENDIF\n}')
        self.assertIsInstance(rule.body[1], ast.IfDef)
        self.assertEqual(rule.body[1].then_body[0].op, "NET")

    def test_device_argument_macro_keeps_conditional_properties_and_payload(self):
        macro, = self.checked("DMACRO P X {\n<AUX> <OTHER> [PROPERTY A\n"
                              "#IFDEF EXTRA\n, B\n#ENDIF\nHIDDEN PROPERTY V, W\n"
                              "#DECRYPT\nLAYER DATA 7\n#ENDCRYPT\n]\n}")
        aux, block = macro.body
        self.assertEqual(aux.layers, ["AUX", "OTHER"])
        self.assertEqual(block.properties, ["A"])
        cond, hidden, wrapper = block.body
        self.assertEqual(cond.then_body[0].properties, ["B"])
        self.assertEqual(hidden.properties, ["V", "W"])
        self.assertEqual(wrapper.body[0].name, "DATA")

    def test_missing_property_closer_does_not_consume_macro_closer(self):
        tree, diagnostics = parse_with_diagnostics("DMACRO M {\n<A> [PROPERTY P\n#DECRYPT\nopaque\n#ENDCRYPT\n}\nLAYER NEXT 2")
        self.assertEqual([d.code for d in diagnostics], ["parser.property.unterminated"])
        macro, following = tree.statements
        self.assertEqual(macro.body[1].body[0].parse_status, "opaque")
        self.assertEqual(following.name, "NEXT")
