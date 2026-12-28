"""Precision argument boundaries and whole-directive diagnostics."""

from tests.parser_checks import CrossParserChecks


HEADS = ("PRECISION", "LAYOUT PRECISION", "DRC RESULTS DATABASE PRECISION")


class PrecisionBoundaryTests(CrossParserChecks):
    def assert_precision(self, node, head, text, arguments):
        self.assertEqual(node.keywords, head.split())
        self.assertEqual(node.arguments, arguments)
        self.assertEqual(node.source_text, text)

    def test_multiline_literals_preserve_declarations(self):
        for head in HEADS:
            for tail, arguments in (("0.375", [0.375]), ("7\n  35", [7, 35])):
                with self.subTest(head=head, tail=tail):
                    body = "\n  ".join(head.split()) + "\n  " + tail
                    src = body + "\nVARIABLE P_AFTER 13\nLAYER P_KEEP 27"
                    tree, _ = self.trees(src)
                    directive, variable, layer = tree.statements
                    self.assert_precision(directive, head, body, arguments)
                    self.assertEqual((variable.name, variable.expr.value), ("P_AFTER", 13))
                    self.assertEqual((layer.name, layer.numbers), ("P_KEEP", [27]))
                    self.check(src)

    def test_integer_variable_ratio(self):
        prefix = "VARIABLE P_DEN 7\nVARIABLE P_NUM 35\n"
        for head in HEADS:
            for gap in (" ", "\n  "):
                with self.subTest(head=head, gap=gap):
                    body = head + " P_DEN" + gap + "P_NUM"
                    src = prefix + body + "\nLAYER P_KEEP 27"
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements],
                                     [*prefix.splitlines(), body, "LAYER P_KEEP 27"])
                    self.assert_precision(tree.statements[2], head, body, ["P_DEN", "P_NUM"])
                    self.check(src)

    def test_precision_after_same_line_variable(self):
        declaration = "VARIABLE P_SCALE 0.375"
        body = "PRECISION P_SCALE"
        src = declaration + " " + body
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements], [declaration, body])
        variable, directive = tree.statements
        self.assertEqual([v.value for v in variable.values], [0.375])
        self.assert_precision(directive, "PRECISION", body, ["P_SCALE"])
        self.check(src)

    def test_malformed_arguments(self):
        cases = (
            ("", [], "missing_argument"),
            ("", [7, 35, 9], "argument_shape"),
            ("", [0], "invalid_value"),
            ("", [-3], "invalid_value"),
            ("", [7, 0], "invalid_value"),
            ("", [1.5, 35], "invalid_value"),
            ("VARIABLE P_ZERO 0\n", ["P_ZERO"], "invalid_value"),
            ("VARIABLE P_NEG -3\n", ["P_NEG", 35], "invalid_value"),
            ("VARIABLE P_FRAC 1.5\n", [7, "P_FRAC"], "invalid_value"),
            ('VARIABLE P_LIST 2 3\n', ["P_LIST"], "invalid_value"),
            ('VARIABLE P_TEXT "foo"\n', ["P_TEXT"], "invalid_value"),
        )
        for head in HEADS:
            for prefix, arguments, reason in cases:
                body = " ".join([head, *map(str, arguments)])
                src = prefix + "  " + body + "\nLAYER P_KEEP 27"
                with self.subTest(directive=body):
                    tree, _ = self.trees(src)
                    directive, layer = tree.statements[-2:]
                    self.assert_precision(directive, head, body, arguments)
                    self.assertEqual(layer.name, "P_KEEP")
                for strict in (True, False):
                    with self.subTest(directive=body, strict=strict):
                        self.check(src, "semantic.directive." + reason, body, strict=strict)

    def test_duplicates_only_count_valid_overlapping_settings(self):
        self.check("PRECISION 10\nLAYOUT PRECISION 11\nDRC RESULTS DATABASE PRECISION 12")
        for head in HEADS:
            first, second = head + " 1", head + " 2"
            code = "semantic.results.duplicate" if head.startswith("DRC") else "semantic.directive.duplicate"
            with self.subTest(head=head):
                self.check(first + "\n" + second, code, second)
                self.check(head + " 0\n" + second, "semantic.directive.invalid_value", head + " 0")
                self.check(first + "\n" + head, "semantic.directive.missing_argument", head)
                self.check("#IFDEF ALT\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
                src = "#IFDEF ALT\n" + first + "\n#ENDIF\n" + second
                self.check(src, code, second, strict=False, severity="warning")
                self.check(src, code, second, strict=True)
