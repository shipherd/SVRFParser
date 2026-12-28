import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmEmptyTests(CrossParserChecks):
    def test_unique_spans_and_format(self):
        for selector in (1, 2, 3):
            for sep in (" ", "\r\n // wrapped\r\n "):
                with self.subTest(selector=selector, sep=sep):
                    body = sep.join(("dfm", "EmPtY", str(selector), "uNiQuE"))
                    src = "Blank = " + body
                    tree, _ = self.trees(src)
                    op = tree.statements[0].expression
                    self.assertEqual((op.op, op.source_text, op.constraints), ("DFM EMPTY", body, []))
                    number, = op.operands
                    flag, = op.modifiers
                    self.assertIsInstance(number, ast.NumberLiteral)
                    self.assertEqual((number.value, number.source_text), (selector, str(selector)))
                    self.assertIsInstance(flag, ast.GeometryOption)
                    self.assertEqual((flag.kind, flag.arguments, flag.source_text), ("UNIQUE", [], "uNiQuE"))
                    self.assertEqual(SvrfPrinter().emit(tree).strip(), f"BLANK = DFM EMPTY {selector} UNIQUE")

    def test_unique_boundaries(self):
        tree, _ = self.trees("Blank = DFM EMPTY 1\nUNIQUE = Blank\nUNIQUE { COPY Blank }")
        blank, assignment, rule = tree.statements
        self.assertEqual((blank.expression.modifiers, assignment.name, rule.name), ([], "UNIQUE", "UNIQUE"))
        tree, _ = self.trees("R { DFM EMPTY 1\nUNIQUE OR Wire\nDFM EMPTY 2 UNIQUE\nUNIQUE::Named OR Wire }")
        first, union, second, qualified = tree.statements[0].body
        self.assertEqual((first.modifiers, union.left.name), ([], "UNIQUE"))
        self.assertEqual((second.modifiers[0].kind, qualified.left.name), ("UNIQUE", "UNIQUE::NAMED"))
        tree, _ = self.trees("R { DFM EMPTY 1 UNIQUE OR Wire }")
        union, = tree.statements[0].body
        self.assertEqual((union.op, union.left.source_text), ("OR", "DFM EMPTY 1 UNIQUE"))

    def test_invalid_selector_and_flag_recovery(self):
        for tail in ("", "UNIQUE", "UNIQUE 2", "0", "4", "-1", "+1", "1.0", "2e0", '"1"', "(2)",
                     "Pick", "$Pick", "1 + 1", "1 2", "1 TAG", "1 UNIQUE 2", "1 UNIQUE UNIQUE",
                     "\n0 UNIQUE", "2 UNIQUE\nUNIQUE"):
            with self.subTest(tail=tail):
                src = "Broken = DFM EMPTY " + tail + "\nKeep = DFM EMPTY 1"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "KEEP")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)

    def test_selector_in_copy_modes(self):
        modes = {1: "SELECT POLYGONS", 2: "CLUSTER", 3: "EDGE"}
        for selector, allowed in modes.items():
            for flag in ("", " UNIQUE"):
                for mode in modes.values():
                    with self.subTest(selector=selector, flag=flag, mode=mode):
                        src = f"Blank = DFM EMPTY {selector}{flag}\nResult = DFM COPY Blank {mode}"
                        self.check(src, None if mode == allowed else "semantic.dfm_copy.layer_kind", "Blank")

    def test_inline_and_aliased_results(self):
        for selector in (1, 2, 3):
            expr = f"DFM EMPTY {selector}"
            for prefix, site in (("", f"({expr})"), (f"Blank = {expr}\nAlias = Blank\n", "Alias")):
                with self.subTest(selector=selector, site=site):
                    self.check(prefix + f"Result = SIZE {site} BY 1",
                               None if selector == 1 else "semantic.size.layer_kind", site)
                    self.check(prefix + f"Result = COPY {site}",
                               "semantic.copy.layer_kind" if selector == 3 else None, site)
