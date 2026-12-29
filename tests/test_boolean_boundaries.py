"""A wrapped Boolean input must not consume the next statement."""

from itertools import product

from svrf_parser import ast, parse
from svrf_parser.lexer import Lexer
from svrf_parser.parser import Parser
from tests.parser_checks import CrossParserChecks


OPS = ("AND", "OR", "XOR")
BREAKS = ("\n", "\r\n")


class BooleanBoundaryTests(CrossParserChecks):
    def test_wrapped_inputs_in_assignments_and_rule_outputs(self):
        a, b, c = map(ast.LayerRef, "ABC")
        inputs = (("B", b), ('"COPY"', ast.StringLiteral("COPY")),
                  ('"EDGE"', ast.StringLiteral("EDGE")), ("Scope::B", ast.LayerRef("SCOPE::B")),
                  ("(COPY B)", ast.UnaryOp("COPY", b)),
                  ("[p = 1]", ast.BinaryOp("=", ast.LayerRef("P"), ast.NumberLiteral(1))))
        for nl, indent in product(BREAKS, ("", "  ")):
            gap = nl + indent
            rows = [(f"A {op}{gap}{rhs}", ast.BinaryOp(op, a, value))
                    for op, (rhs, value) in product(OPS, inputs)]
            rows += [(f"A AND{gap}B OR{gap}C", ast.BinaryOp("OR", ast.BinaryOp("AND", a, b), c)),
                     (f"A OR{gap}B AND{gap}C", ast.BinaryOp("OR", a, ast.BinaryOp("AND", b, c)))]
            for prefix in ("X = ", ""):
                with self.subTest(nl=nl, indent=indent, prefix=prefix):
                    src = nl.join(["R {", *(prefix + text for text, _ in rows), "}"])
                    tree, _ = self.trees(src)
                    rule, = tree.statements
                    for stmt, (text, expected) in zip(rule.body, rows, strict=True):
                        node = stmt.expression if prefix else stmt
                        self.assertTrue(node.structurally_equal(expected), text)
                        self.assertEqual(node.source_text, text)

    def test_standalone_operations_and_declarations(self):
        for nl, op in product(BREAKS, OPS):
            following = ("COPY B", "COPY 1", "AND B C", "OR B C", "XOR B C",
                         "SIZE B BY 1", "DFM PROPERTY B [p = 1]",
                         "LAYER New 1", "Y = COPY B", '"COPY" = B', "Q::R { COPY B }",
                         f"[PROPERTY P{nl}P = 1{nl}]")
            first = "X = A " + op
            with self.subTest(nl=nl, op=op):
                src = nl.join(first + nl + "  " + tail for tail in following)
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), 2 * len(following))
                for i, tail in enumerate(following):
                    stmt, after = tree.statements[2*i:2*i+2]
                    self.assertEqual((stmt.source_text, after.source_text), (first, tail))
                    self.assertTrue(stmt.expression.structurally_equal(ast.UnaryOp(op, ast.LayerRef("A"))))
                    control, = parse(tail, strict=True).statements
                    self.assertTrue(after.structurally_equal(control), tail)

    def test_explicit_group_keeps_a_prefix_operation_as_rhs(self):
        for nl, op in product(BREAKS, OPS):
            with self.subTest(nl=nl, op=op):
                expr = f"(A {op}{nl}COPY B)"
                tree, _ = self.trees(f"X = {expr}{nl}COPY C")
                first, second = tree.statements
                expected = ast.BinaryOp(op, ast.LayerRef("A"), ast.UnaryOp("COPY", ast.LayerRef("B")))
                self.assertTrue(first.expression.structurally_equal(expected))
                self.assertEqual((first.expression.source_text, second.source_text), (expr, "COPY C"))

    def test_count_mode_and_quoted_mode_are_distinct(self):
        for nl in BREAKS:
            rows = ("CONNECTED B", "NOT CONNECTED B", "LVSCAREFUL B", ">= 2",
                    '"CONNECTED"', "CONNECTED::B", "CONNECTED = COPY B")
            tree, _ = self.trees(nl.join("X = A AND" + nl + row for row in rows))
            first, negated, careful, count, quoted, qualified, unary, after = tree.statements
            for stmt, mode in zip((first, negated, careful), ("CONNECTED", "NOT CONNECTED", "LVSCAREFUL")):
                self.assertEqual(stmt.expression.modifiers, [mode])
                self.assertEqual([v.name for v in stmt.expression.operands], ["A", "B"])
            self.assertEqual(count.expression.constraints[0].source_text, ">= 2")
            self.assertEqual(quoted.expression.right.value, "CONNECTED")
            self.assertEqual(qualified.expression.right.name, "CONNECTED::B")
            self.assertIsInstance(unary.expression, ast.UnaryOp)
            self.assertEqual(after.name, "CONNECTED")

    def test_prefix_and_keeps_its_first_input(self):
        tree, _ = self.trees("X = AND\n  COPY 1")
        stmt, = tree.statements
        expected = ast.UnaryOp("AND", ast.UnaryOp("COPY", ast.NumberLiteral(1)))
        self.assertTrue(stmt.expression.structurally_equal(expected))

    def test_statement_slice_agrees_with_expression_boundary(self):
        for op, tail in product(OPS, ("COPY B", "OR B C", "[PROPERTY P\nP = 1\n]", "B = C")):
            with self.subTest(op=op, tail=tail):
                text = f"X = A {op}\n  {tail}"
                parser = Parser(Lexer(text).tokens(), source_text=text)
                unit = parser._segmenter.statement_unit(0, "top")
                self.assertEqual(parser.tokens[unit.end].offset, text.index(tail))
                self.assertFalse(unit.continued_across_newline)
