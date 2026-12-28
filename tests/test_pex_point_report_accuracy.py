"""POINT2POINT option order and the boundary between filenames and layers."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "PEX REPORT POINT2POINT"


class PointReportAccuracy(CrossParserChecks):
    def test_ordered_fields_preserve_filename_spelling(self):
        for unit, output, mode, choice in (
            ("DBU", "09.4e-3", "SOURCENAMES CALIBREVIEW", "OPEN"),
            ("UNIT_LENGTH", "COPY/out", "LAYOUTNAMES", "SHORT"),
            ("DBU", "DONUT/out", "SOURCENAMES", "OPEN"),
        ):
            with self.subTest(output=output):
                src = "\n".join((HEAD, unit, "0007 " + output, mode, "SAMEPORT " + choice))
                tree, _ = self.trees(src)
                self.check(src)
                report, = tree.statements
                units, pairs, result, *options, port = report.arguments
                self.assertIsInstance(pairs, ast.TraceName)
                self.assertIsInstance(result, ast.TraceName)
                self.assertEqual((units.kind, pairs.name, result.name), (unit, "0007", output))
                self.assertEqual([opt.kind for opt in options], mode.split())
                self.assertEqual((port.kind, port.arguments[0].kind), ("SAMEPORT", choice))

    def test_complete_prefix_does_not_take_the_last_field(self):
        for fields, following in (
            ("0007", "AND 12 >= 2"),
            ("0007", "NET 12 ?"),
            ("0007 008", "WITH WIDTH 12 > 2"),
            ("0007 LAYOUTNAMES", "NOT AREA 12 > 2"),
            ("0007 SOURCENAMES CALIBREVIEW", "NOT WITH WIDTH 12 > 2"),
            ("0007 SAMEPORT OPEN", "AND 12\n>= 2"),
            ("0007 SAMEPORT SHORT", "NOT DONUT 12"),
            ("0007 SAMEPORT SHORT", "WITH TEXT 12 ?"),
        ):
            with self.subTest(fields=fields, following=following):
                self.assert_split(HEAD + " " + fields, " ", following)

    def test_numeric_layer_is_not_an_output_or_a_port_choice(self):
        for following in ("12 AND >= 2", "12 ANGLE > 2", "12 SIZE BY 3", "12 DONUT",
                          "12 HOLES INNER", "12 RECTANGLE", '12 WITH TEXT "wire" PRIMARY ONLY'):
            for gap in (" ", " // next\r\n"):
                with self.subTest(following=following, gap=gap):
                    self.assert_split(HEAD + " 0007", gap, following)
        self.assert_split(HEAD + " 0007 008", " ", "12 AND >= 2")
        self.assert_split(HEAD + " 0007 SAMEPORT", " ", "12 ANGLE > 2",
                          "semantic.directive.invalid_value", "SAMEPORT")
        self.assert_split(HEAD + " DBU", "\n", "12 SIZE BY 3",
                          "semantic.directive.argument_shape", HEAD + " DBU")

    def assert_split(self, body, gap, following, code=None, site=""):
        src = body + gap + following
        tree, _ = self.trees(src)
        self.check(src, code, site)
        report, kept = tree.statements
        self.assertEqual((report.source_text, kept.source_text), (body, following))
        self.assertEqual((report.end_offset, kept.start_offset), (len(body), len(body + gap)))

    def test_misplaced_fields_leave_the_next_operation_intact(self):
        for fields, site, following in (
            ("0007 DBU", "DBU", "AND 12 >= 2"),
            ("0007 CALIBREVIEW SOURCENAMES", "SOURCENAMES", "12 ANGLE > 2"),
            ("0007 SAMEPORT SHORT SOURCENAMES", "SOURCENAMES", "WITH WIDTH 12 > 2"),
            ("0007 LAYOUTNAMES 008", "008", "12 SIZE BY 3"),
            ("0007 SAMEPORT 008", "008", "12 AND >= 2"),
        ):
            with self.subTest(fields=fields):
                body = HEAD + " " + fields
                src = body + " " + following + "\nLAYER Kept 91"
                pos = body.rindex(site)
                self.check(src, "validation.parse_error", site)
                self.check_diagnostics(src, [
                    ("parser.parse_error", "warning", pos, pos + len(site)),
                    ("semantic.error_node", "error", 0, len(body)),
                ], strict=False)
                tree, _ = parse_with_diagnostics(src)
                error, kept, _ = tree.statements
                self.assertEqual((error.source_text, kept.source_text), (body, following))
