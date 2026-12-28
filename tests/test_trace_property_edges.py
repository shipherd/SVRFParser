from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class TracePropertyEdgeTests(CrossParserChecks):
    def test_required_clause_values(self):
        for tail, token in (
            ('CELL LIST SCALE 2 UNITS "u"', "SCALE"),
            ('NO CELL LIST SCALE 2 UNITS "u"', "SCALE"),
            ('SCALE UNITS "u"', "UNITS"),
            ('SCALE 2 UNITS CELL LIST groupA', "CELL"),
        ):
            with self.subTest(tail=tail):
                src = "TRACE PROPERTY Part a b " + tail + " TRACE PROPERTY NO"
                self.check(src, "validation.parse_error", token)
                tree, _ = parse_with_diagnostics(src)
                self.assertEqual(tree.statements[-1].device, "NO")

    def test_device_and_disable(self):
        self.check("TRACE PROPERTY 7 a b", "semantic.trace_property.name", "7")
        self.check("TRACE PROPERTY NO(model) a b", "validation.parse_error", "(")
        self.check_diagnostics("TRACE PROPERTY TRACE PROPERTY NO", [
            ("semantic.trace_property.missing_device", "error", 0, len("TRACE PROPERTY")),
        ])

    def test_same_line_recovery(self):
        for bad in ("Part a b (", "Part a b 2 (low", "Part [ broken",
                    "Part a b CELL LIST", "Part a b SCALE", "Part a b SCALE 2 UNITS"):
            with self.subTest(bad=bad):
                first = "TRACE PROPERTY " + bad
                src = first + " TRACE PROPERTY Kept x y"
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual(len(errors), 1)
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual(error.source_text, first)
                self.assertEqual(kept.device, "Kept")

    def test_quoted_names_and_balanced_body(self):
        body = "[ nested([v]) TRACE PROPERTY Hidden a b ]"
        src = ('TRACE PROPERTY "NO"(model) a b STRING CELL LIST "SCALE" SCALE 2 UNITS "CELL" '
               'TRACE PROPERTY Part ' + body + ' TRACE PROPERTY NO')
        tree, _ = self.trees(src)
        named, program, off = tree.statements
        self.assertEqual(named.args[3].value.value, "SCALE")
        self.assertEqual(program.args[0].value, body)
        self.assertEqual(off.device, "NO")
