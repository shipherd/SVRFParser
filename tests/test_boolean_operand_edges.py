from tests.parser_checks import CrossParserChecks


class BooleanOperandEdgeTests(CrossParserChecks):
    def test_standalone_not_requires_a_second_layer(self):
        setup = "LAYER WireQ 1\nLAYER PadQ 2\n"
        for expr in ("NOT WireQ", "NOT CONNECTED::SRC"):
            self.check(setup + "R { X = EXT WireQ < 1\n" + expr + " }", "semantic.drc.missing_operand", expr)
        for expr in ("NOT WireQ PadQ", "! WireQ", "NOT ANGLE WireQ > 0"):
            self.check(setup + "R { " + expr + " }")

    def single(self, source):
        tree, _ = self.trees(source)
        node, = tree.statements
        return node

    def test_adjacent_prefix_checks(self):
        for first in ("AND EDGE", "AND EDGE A", "A AND EDGE", "OR EDGE A B", "A OR EDGE B"):
            for second in ("COPY C", "NOT TOUCH EDGE C D", "NOT TOUCH EDGE C D ENDPOINT ONLY", "OR EDGE C D"):
                with self.subTest(first=first, second=second):
                    rule = self.single(f"R {{ {first} {second} }}")
                    self.assertEqual([x.source_text for x in rule.body], [first, second])

    def test_grouped_input_starts_a_new_infix_check(self):
        for op in ("NOT TOUCH EDGE", "OR EDGE"):
            second = f"(COPY C) {op} D"
            rule = self.single("R {\nAND EDGE\n  " + second + "\n}")
            first, following = rule.body
            self.assertEqual((first.source_text, first.operand.name), ("AND EDGE", "EDGE"))
            self.assertEqual((following.source_text, following.left.op), (second, "COPY"))

    def test_nested_and_operands(self):
        for expr in ("A AND COPY B", "AND A (COPY B)", "AND COPY A COPY B", "OR EDGE A COPY B",
                     "NOT TOUCH EDGE A COPY B"):
            with self.subTest(expr=expr):
                rule = self.single(f"R {{ {expr} }}")
                node, = rule.body
                self.assertEqual((node.right.op, node.right.operand.name), ("COPY", "B"))
        for expr in ("AND A COPY B CONNECTED", "AND A\n  (COPY B) NOT CONNECTED"):
            node = self.single("X = " + expr)
            self.assertEqual(node.expression.operands[1].op, "COPY")
            self.assertEqual(len(node.expression.modifiers), 1)

    def test_infix_after_complete_operation(self):
        rule = self.single("R { A OR EDGE B NOT TOUCH EDGE C }")
        node, = rule.body
        self.assertEqual((node.op, node.left.op, node.right.name), ("NOT TOUCH EDGE", "OR EDGE", "C"))
        rule = self.single("R { NOT TOUCH EDGE COPY A B }")
        node, = rule.body
        self.assertEqual((node.left.op, node.left.operand.name, node.right.name), ("COPY", "A", "B"))
        for tail, op in (("NOT TOUCH EDGE C", "NOT TOUCH EDGE"), ("NOT TOUCH EDGE COPY C", "NOT TOUCH EDGE"),
                         ("NOT TOUCH EDGE C ENDPOINT ONLY", "NOT TOUCH EDGE"), ("OR EDGE C", "OR EDGE"),
                         ("AND COPY C", "AND"), ("OR C", "OR")):
            with self.subTest(tail=tail):
                rule = self.single(f"R {{ OR EDGE A B {tail} }}")
                node, = rule.body
                self.assertEqual((node.op, node.source_text), (op, "OR EDGE A B " + tail))
