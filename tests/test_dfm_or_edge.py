from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmOrEdgeTests(CrossParserChecks):
    def test_selection_and_spans(self):
        for sep in (" ", "\r\n// wrapped\r\n "):
            for flag in ("", "cOnflicts", "both"):
                with self.subTest(sep=sep, flag=flag):
                    body = sep.join(("dfm", "Or", "edge", "TraceA", "TraceB"))
                    if flag:
                        body += sep + flag
                    tree, _ = self.trees("Result = " + body + "\nAfter = Result")
                    result, after = tree.statements
                    op = result.expression
                    self.assertIsInstance(op, ast.DRCOp)
                    self.assertEqual((op.op, op.source_text, op.constraints, after.name),
                                     ("DFM OR EDGE", body, [], "AFTER"))
                    self.assertTrue(all(isinstance(a, ast.LayerRef) for a in op.operands))
                    self.assertEqual([a.source_text for a in op.operands], ["TraceA", "TraceB"])
                    if flag:
                        option, = op.modifiers
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.arguments, option.source_text), (flag.upper(), [], flag))
                    else:
                        self.assertEqual(op.modifiers, [])
                    self.assertEqual(SvrfPrinter().emit(op), ("DFM OR EDGE TRACEA TRACEB " + flag.upper()).strip())

    def test_layer_forms(self):
        tree, _ = self.trees('X = DFM OR EDGE TraceA\nY = DFM OR EDGE (A OR B) 17 "Both" conflicts')
        x, y = (s.expression for s in tree.statements)
        self.assertEqual(([a.name for a in x.operands], x.modifiers), (["TRACEA"], []))
        grouped, number, quoted = y.operands
        self.assertIsInstance(grouped, ast.BinaryOp)
        self.assertIsInstance(number, ast.NumberLiteral)
        self.assertIsInstance(quoted, ast.StringLiteral)
        self.assertEqual([a.source_text for a in y.operands], ["(A OR B)", "17", '"Both"'])
        self.assertEqual(y.modifiers[0].kind, "CONFLICTS")

    def test_grouped_option_names_round_trip(self):
        tree, _ = self.trees("X = DFM OR EDGE (Both) (Conflicts) BOTH")
        op = tree.statements[0].expression
        self.assertEqual([a.name for a in op.operands], ["BOTH", "CONFLICTS"])
        self.assertEqual(SvrfPrinter().emit(op), "DFM OR EDGE (BOTH) (CONFLICTS) BOTH")

    def test_keyword_boundaries(self):
        tree, _ = self.trees("X = DFM OR EDGE Both::One\nConflicts::Two\nBOTH\n"
                             "Conflicts = X\nBoth { DFM OR EDGE X }")
        x, assignment, rule = tree.statements
        self.assertEqual([a.name for a in x.expression.operands], ["BOTH::ONE", "CONFLICTS::TWO"])
        self.assertEqual((x.expression.modifiers[0].kind, assignment.name, rule.name), ("BOTH", "CONFLICTS", "BOTH"))

    def test_directive_prefix_before_flag(self):
        tree, _ = self.trees("X = DFM OR EDGE\nMask\nBOTH\nY = DFM OR EDGE A (Mask) CONFLICTS\nLAYER Next 8")
        x, y, after = tree.statements
        self.assertEqual([a.name for a in x.expression.operands], ["MASK"])
        self.assertEqual([a.name for a in y.expression.operands], ["A", "MASK"])
        self.assertEqual(after.name, "NEXT")

    def test_infix_boundaries(self):
        tree, _ = self.trees("CheckA { DFM OR EDGE A\nBoth AND B\nDFM OR EDGE C BOTH\n"
                             "Conflicts OR D\nDFM OR EDGE E F CONFLICTS OR G }")
        a, b, c, d, e = tree.statements[0].body
        self.assertEqual((a.source_text, b.left.name), ("DFM OR EDGE A", "BOTH"))
        self.assertEqual((c.source_text, d.left.name), ("DFM OR EDGE C BOTH", "CONFLICTS"))
        self.assertEqual((e.op, e.left.source_text), ("OR", "DFM OR EDGE E F CONFLICTS"))

    def test_strict_errors_and_recovery(self):
        for tail, site in (("", "After"), ("BOTH", "BOTH"), ("\nCONFLICTS A", "CONFLICTS"),
                           ("A BOTH BOTH", "BOTH"), ("A CONFLICTS\nCONFLICTS", "CONFLICTS"),
                           ("A CONFLICTS BOTH", "BOTH"), ("A BOTH\nCONFLICTS", "CONFLICTS"),
                           ("A BOTH Extra", "Extra"), ("A CONFLICTS 2", "2"), ('A BOTH "More"', '"More"'),
                           ("A BOTH (B)", "("), ("A (B OR C", "("), ("A >= 1", ">="),
                           ("A BOTH < 2", "<"), ("A BOTH\n>= 3", ">="), ("A [bad=1]", "["),
                           ("[bad=1]", "["), ("A BOTH\n[bad=1]", "[")):
            with self.subTest(tail=tail):
                src = "Broken = DFM OR EDGE " + tail + "\nAfter = 7"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, after = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(after.name, "AFTER")
                self.check(src, "validation.parse_error", site)

    def test_layer_references(self):
        prefix = "LAYER TraceA 1\nLAYER TraceB 2\nX = DFM OR EDGE TraceA "
        self.check(prefix + "TraceB BOTH")
        self.check(prefix + "Missing CONFLICTS", "semantic.reference.undefined", "Missing")
