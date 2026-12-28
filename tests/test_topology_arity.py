"""Two-layer prefix operations must own both operands and no trailing layer."""

from tests.parser_checks import CrossParserChecks, check_matrix


class TopologyArity(CrossParserChecks):
    operations = ("CUT", "TOUCH", "ENCLOSE", "INTERACT", "NOT INTERACT", "INSIDE", "OUTSIDE")

    def test_assignment_and_continuation(self):
        for op in self.operations:
            for gap in (" ", " // next layer\r\n"):
                with self.subTest(op=op, gap=gap):
                    src = f"LAYER TopQ 1\nLAYER BaseQ 2\nOutQ = {op} TopQ{gap}BaseQ\nNextQ = COPY 1"
                    tree, _ = self.trees(src)
                    self.check(src)
                    _, _, assignment, following = tree.statements
                    self.assertEqual(assignment.expression.op, op)
                    self.assertEqual([a.name for a in assignment.expression.operands], ["TOPQ", "BASEQ"])
                    self.assertEqual(following.source_text, "NextQ = COPY 1")

    def test_arity_and_recovery(self):
        cases = []
        for op in self.operations:
            short = f"Q = {op} 1"
            long = short + " 2 35"
            code = "semantic." + op.lower().replace(" ", "_") + ".arity"
            for following in ("", "\nNextQ = COPY 1"):
                cases.append((short + following, [("semantic.drc.missing_operand", "error", 4, len(short))]))
                cases.append((long + following, [(code, "error", len(long)-2, len(long))]))
        check_matrix(self, cases, strict=True)

    def test_other_expression_heads(self):
        for op in ("INSIDE", "OUTSIDE"):
            for expr in (f"1 {op} 2", f"{op} EDGE 1 2", f"NOT {op} 1 2"):
                with self.subTest(expr=expr):
                    tree, _ = self.trees("Q = " + expr)
                    row, = tree.statements
                    self.assertEqual(row.expression.source_text, expr)

    def test_missing_switch_has_a_single_diagnostic(self):
        self.check("LVS IGNORE PORTS", "semantic.directive.missing_argument", "LVS IGNORE PORTS")
        self.check("LVS IGNORE PORTS BAD", "semantic.directive.invalid_value", "LVS IGNORE PORTS BAD")

    def test_not_layer_and_unary_forms(self):
        for expr in ("NOT 1", "not TopQ", "(NOT TopQ)"):
            self.check("LAYER TopQ 1\nQ = " + expr, "semantic.drc.missing_operand", expr)
        for expr in ("NOT 1 2", "1 NOT 2", "NOT ANGLE 1 > 45", "NOT TOUCH 1 2", "!1"):
            self.check("Q = " + expr)
        self.check("VARIABLE V (!1)")
