"""Probe file ownership at filename, flag and operation boundaries."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "PEX PROBE FILE"


class PexProbeFileAccuracy(CrossParserChecks):
    def test_layer_first_operations_keep_their_input(self):
        for tail in ("1 COPY", "1 SIZE BY 2", "1 RECTANGLE == 2", "1 HOLES INNER",
                     "1 DONUT", "1 ANGLE == 90", "1 AND >= 2", "1 PUSH",
                     "1 GROW TOP BY 2", "1 CONVEX EDGE == 1", "1 EXPAND EDGE BY 2"):
            for row, gap in ((HEAD, " "), (HEAD + " $ROOT/Run.in PROTECT", "\r\n")):
                with self.subTest(row=row, tail=tail):
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    probe, kept = tree.statements
                    self.assertEqual((probe.source_text, kept.source_text), (row, tail))
                    if row == HEAD:
                        self.assertEqual(probe.arguments, [])
                        self.check(src, "semantic.directive.missing_argument", HEAD)
                    else:
                        self.check(src)

    def test_prefix_operation_has_its_own_layer(self):
        for fields, tail in (('"two words"', "NOT RECTANGLE 1"),
                             ("Data", "NOT DONUT 1"),
                             ("Data PROTECT", "WITH WIDTH 1 < 2"),
                             ("Data PROBEPORT", "NOT WITH WIDTH 1 < 2"),
                             ("Data PROTECT PROBEPORT", "AND 1 >= 2"),
                             ("Data", "NET 1 ?"),
                             ('"PROBEPORT"', 'WITH TEXT 1\n"pin"'),
                             ("Data PROTECT", "PUSH 1"),
                             ("Data", "COPY EXPAND EDGE 1 BY 2"),
                             ("Data", "SHRINK 1 LEFT BY 2")):
            with self.subTest(fields=fields, tail=tail):
                row = HEAD + " " + fields
                src = row + " " + tail
                tree, _ = self.trees(src)
                self.check(src)
                probe, kept = tree.statements
                self.assertEqual((probe.source_text, kept.source_text), (row, tail))

    def test_literal_path_and_component_variables(self):
        for raw, expected in ((r'"a \"b\"/file"', 'a "b"/file'),
                              ("'$ROOT/Run 1/PROTECT'", "$ROOT/Run 1/PROTECT"),
                              ("Protect/$ROOT/${RUN}/cost$", None)):
            with self.subTest(raw=raw):
                src = HEAD + " " + raw + " PROBEPORT"
                tree, _ = self.trees(src)
                self.check(src)
                name, option = tree.statements[0].arguments
                self.assertEqual((name.source_text, option.kind), (raw, "PROBEPORT"))
                if expected is None:
                    self.assertIsInstance(name, ast.TraceName)
                    self.assertEqual(name.name, raw)
                else:
                    self.assertIsInstance(name, ast.StringLiteral)
                    self.assertEqual(name.value, expected)
        for raw in ("folder/$", "folder/${RUN", '"dir/${}/file"', "'${RUN/sub}/out'"):
            with self.subTest(raw=raw):
                src = HEAD + " " + raw + " PROTECT\n1 COPY"
                self.trees(src)
                self.check(src, "semantic.directive.invalid_value", raw)

    def test_recovery_stops_before_the_left_layer(self):
        for bad, site in (('first "second"', '"second"'), ("first,second", ","),
                          ("first PROTECT PROTECT", "PROTECT"), (r'"open\"', r'"open\"')):
            with self.subTest(bad=bad):
                row = HEAD + " " + bad
                tail = "1 SIZE BY 2"
                declaration = "LAYER Kept 8"
                src = "\n".join((row, tail, declaration))
                self.check(src, "validation.parse_error", site)
                start = row.rindex(site)
                self.check_diagnostics(src, [
                    ("semantic.error_node", "error", 0, len(row)),
                    ("parser.parse_error", "warning", start, start + len(site)),
                ], strict=False)
                tree, _ = parse_with_diagnostics(src)
                self.assertEqual([n.source_text for n in tree.statements], [row, tail, declaration])
