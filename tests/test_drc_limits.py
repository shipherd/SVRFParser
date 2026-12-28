"""DRC count domains, option ownership and recovery at statement boundaries."""

import json
import os

from svrf_parser import ast, drc_limits, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CELL = "DRC MAXIMUM CELL NAME LENGTH"
LABELS = "DRC MAXIMUM UNATTACHED LABEL WARNINGS"
RESULTS = "DRC MAXIMUM RESULTS"
DENSITY = RESULTS + " DENSITY"
LIMITS = (CELL, LABELS, DENSITY)
PRINT = DENSITY + " PRINT ALSO"
MISSING = "semantic.directive.missing_argument"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.results.duplicate"
SYNTAX = "validation.parse_error"


class DrcLimitsTests(CrossParserChecks):
    def test_exact_heads_and_wrapped_fields(self):
        self.assertEqual(drc_limits.HEADS, {tuple(h.split()) for h in LIMITS})
        for header in (*LIMITS, PRINT):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(header=header, gap=gap):
                    row = gap.join([*header.lower().split(), "37"])
                    src = "  " + row + " // tail\n"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, (DENSITY if header == PRINT else header).split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    *options, count = node.arguments
                    self.assertIsInstance(count, ast.NumberLiteral)
                    self.assertEqual((count.value, count.start_offset, count.end_offset),
                                     (37, src.index("37"), 2 + len(row)))
                    self.assertEqual(len(options), int(header == PRINT))
                    if options:
                        option, = options
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.arguments), ("PRINT ALSO", []))
                        self.assertEqual((option.start_offset, option.end_offset),
                                         (src.index("print"), src.index("also") + 4))

    def test_density_flags_and_independent_routes(self):
        for header in (DENSITY, PRINT):
            row = header + "\naLl"
            tree, _ = self.trees(row)
            self.check(row)
            node, = tree.statements
            self.assertEqual(node.keywords, DENSITY.split())
            self.assertEqual([x.kind for x in node.arguments], ["PRINT ALSO", "ALL"] if header == PRINT else ["ALL"])
            flag = node.arguments[-1]
            self.assertEqual((flag.arguments, flag.start_offset, flag.end_offset), ([], len(row)-3, len(row)))
        rows = [(RESULTS, "ESTIMATE 5"), ("DRC MAXIMUM VERTEX", "7"), (RESULTS + " NAR", "ALL"),
                (DENSITY, "PRINT ALSO 0"), (CELL, "31"), (LABELS, "0")]
        for gap in (" ", "\n"):
            src = gap.join(h + " " + tail for h, tail in rows)
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual([n.keywords for n in tree.statements], [h.split() for h, _ in rows])
            self.assertEqual([n.source_text for n in tree.statements], [h + " " + tail for h, tail in rows])
        self.check(RESULTS + " 25\n" + PRINT + " 0\nDRC CHECK MAP Shape Out MAXIMUM RESULTS 17")

    def test_integer_limits_and_scalar_roles(self):
        for header in (*LIMITS, PRINT):
            with self.subTest(header=header):
                self.check(header + " 1")
                if header == CELL:
                    self.check(header + " 0", INVALID, "0")
                else:
                    self.check(header + " 0")
                for bad in ("-3", "7.125", "(7 / 2)", "2 - 9"):
                    self.trees(header + " " + bad)
                    self.check(header + " " + bad, INVALID, bad)
                    self.check(header + " " + bad, INVALID, bad, strict=False)
                self.check(header + " 1 / 0", "semantic.numeric.domain", "1 / 0")
                self.check("VARIABLE Budget 6.25\n" + header + " Budget", INVALID, "Budget")
                self.check("VARIABLE Budget ENVIRONMENT\n" + header + " Budget")
                self.check(header + " noBudget", "semantic.reference.scalar_undefined", "noBudget")
                use = header + " Future"
                self.check_diagnostics(use + "\nVARIABLE Future 5", [
                    ("semantic.variable.before_definition", "error", len(header) + 1, len(use))])
                src = "VARIABLE Print::Cap 19\n" + header + " (Print::Cap\n + 3)"
                tree, _ = self.trees(src)
                self.check(src)
                _, directive = tree.statements
                count = directive.arguments[-1]
                self.assertIsInstance(count, ast.BinaryOp)
                self.assertEqual((count.left.name, count.left.source_text), ("PRINT::CAP", "Print::Cap"))
                self.assertEqual(list(drc_limits.fields(directive)), [("scalar", count)])
        tree, _ = self.trees(DENSITY + ' All::"MiX Case"')
        ref, = tree.statements[0].arguments
        self.assertEqual((ref.name, ref.source_text), ("ALL::MiX Case", 'All::"MiX Case"'))

    def test_cell_limit_guard_coverage(self):
        first, second = CELL + " 31", CELL + " 63"
        self.check(first + "\n" + second, DUPLICATE, second)
        self.check("#IFDEF Mode\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        self.check("#IFDEF Mode\n" + first + "\n#ENDIF\n" + second, DUPLICATE, second, False, "warning")
        self.check("#DECRYPT\n" + first + "\n#ENDCRYPT\n" + second, DUPLICATE, second)
        self.check("DMACRO Unused {\n" + first + "\n}\n" + second)
        self.check(LABELS + " 7\n" + LABELS + " 9\n" + DENSITY + " ALL\n" + PRINT + " 2")

    def test_suffix_collisions_and_neighboring_statements(self):
        tree, _ = self.trees(RESULTS + " Density::Budget")
        node, = tree.statements
        self.assertEqual((node.keywords, node.arguments[0].source_text), (RESULTS.split(), "Density::Budget"))
        for row in (RESULTS, *LIMITS, PRINT):
            for tail in ("Density = COPY 1", "Density::Local { COPY 3 }", "ALL = COPY 1",
                         "PRINT { COPY 2 }", "LAYER Wire 17"):
                with self.subTest(row=row, tail=tail):
                    src = row + " " + tail
                    tree, _ = self.trees(src)
                    self.check(src, MISSING, row)
                    node, following = tree.statements
                    self.assertEqual((node.source_text, following.source_text), (row, tail))
        for header in LIMITS:
            row = header + " 29"
            for tail in ("ALL::out = COPY 9", "2 AND 3", "AND 3 4", "(1) AND 2", 'LAYOUT PATH "Job/Keep.Abc"'):
                for gap in (" ", "\n"):
                    with self.subTest(header=header, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, following = tree.statements
                        self.assertEqual((node.source_text, following.source_text), (row, tail))
                        self.assertEqual((node.end_offset, following.start_offset), (len(row), len(row + gap)))

    def test_incomplete_or_extra_fields(self):
        for header in (*LIMITS, PRINT):
            self.check(header, MISSING, header)
            for bad, site in (('"7"', '"7"'), ("2\n3", "3"), ("11 Extra", "Extra"), ("Other::", "::"),
                              ("ESTIMATE 4", "ESTIMATE"), ("7 PRINT ALSO", "PRINT")):
                self.check(header + " " + bad, SYNTAX, site)
        for header in (CELL, LABELS):
            self.check(header + " ALL", SYNTAX, "ALL")
            self.check(header + " PRINT ALSO 7", SYNTAX, "PRINT")
        for bad, site in (("PRINT", "PRINT"), ("PRINT 5", "5"), ("ALSO 9", "ALSO"), ("ALL 6", "6"),
                          ("ALL ALL", "ALL"), ("PRINT ALSO PRINT ALSO 1", "PRINT"), ("PRINT ALSO ALL 3", "3")):
            self.check(DENSITY + " " + bad, SYNTAX, site)

    def test_recovery_keeps_the_following_statement(self):
        for bad in (CELL + " 4\n6", LABELS + ' "bad"', PRINT + " (3 +", DENSITY + " ALL [ inner = COPY 1 ]",
                    DENSITY + " PRINT", CELL + " 4 extra"):
            for tail in ("Kept::X = COPY 1", "Keep { COPY 1 }", "LAYER Wire 3", "2 AND 3", RESULTS + " ALL"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, gap=gap, tail=tail):
                        self.assert_recovery(bad, gap, tail)
        self.assert_recovery(CELL + " Scope::", "\n", "Keep = COPY 1")
        self.assert_recovery(DENSITY + " PRINT", " ", "ALSO = COPY 1")
        for header in (CELL, LABELS):
            prefix, word = header.rsplit(" ", 1)
            self.assert_recovery(prefix, " ", word + "::Kept = COPY 1")

    def assert_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            left, right = root["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad + gap), len(src))))
