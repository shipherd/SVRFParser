"""Typed OASIS conversion arguments, numeric domains and statement ownership."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


CIRCLE = "LAYOUT CONVERT CIRCLE"
SAMPLE = "LAYOUT CONVERT MULTIGON SAMPLE"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.layout_curves.duplicate_circle"


class LayoutCurvesTests(CrossParserChecks):
    def test_circle_count_or_auto(self):
        for field in ("aUtO", "4", "+72"):
            with self.subTest(field=field):
                src = "layout\nconvert circle\n" + field
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, CIRCLE.split())
                self.assertEqual(node.source_text, src)
                arg, = node.arguments
                self.assertEqual((arg.start_offset, arg.end_offset), (src.index(field), len(src)))
                if field.upper() == "AUTO":
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments), ("AUTO", []))
                else:
                    self.assertIsInstance(arg, ast.NumberLiteral)
                    self.assertEqual(arg.value, int(field))

    def test_multigon_methods_and_wrapped_spans(self):
        for method, number in (("deviation", "2.5e-3"), ("EdgeLength", "+1.25"), ("edgelength", "2")):
            with self.subTest(method=method, number=number):
                clause = method + " // wrapped\n  " + number
                src = "layout convert\nmultigon\nsample\n" + clause
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, SAMPLE.split())
                self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                option, = node.arguments
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text), (method.upper(), clause))
                value, = option.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, float(number))
                self.assertEqual((value.start_offset, value.end_offset), (src.index(number), len(src)))

    def test_circle_conversion_severities(self):
        prefix = "LAYOUT INPUT EXCEPTION SEVERITY CIRCLE "
        for level in (3, 4):
            self.check(prefix + str(level) + "\n" + CIRCLE + " AUTO")
        self.check(prefix + "5", "semantic.layout_exception.level", "5")

    def test_numeric_domains(self):
        for prefix, values in ((CIRCLE, ("-6", "0", "3", "4.5")),
                               (SAMPLE + " DEVIATION", ("0", "-0.25")),
                               (SAMPLE + " EDGELENGTH", ("-1", "0.0"))):
            for value in values:
                with self.subTest(prefix=prefix, value=value):
                    src = prefix + "\n" + value
                    self.trees(src)
                    self.check(src, INVALID, value)

    def test_only_circle_is_once_per_configuration(self):
        first, second = CIRCLE + " AUTO", CIRCLE + " 8"
        self.check(first + "\n" + second, DUPLICATE, second)
        branches = "#IFDEF CURVES\n" + first + "\n#ELSE\n" + second + "\n#ENDIF"
        self.trees(branches)
        self.check(branches)
        self.check(branches + "\n" + second, DUPLICATE, second)
        partial = "#IFDEF CURVES\n" + first + "\n#ENDIF\n" + second
        self.check(partial, DUPLICATE, second, strict=False, severity="warning")
        self.check(partial, DUPLICATE, second)
        src = first + "\n" + SAMPLE + " DEVIATION 0.02\n" + SAMPLE + " EDGELENGTH 0.5"
        self.trees(src)
        self.check(src)

    def test_adjacent_statements(self):
        for stmt in (CIRCLE + " AUTO", CIRCLE + " 16", SAMPLE + " EDGELENGTH 0.25"):
            for following in (" AUTO = COPY M1", " DEVIATION { COPY M1 }",
                              "\nEDGELENGTH::wire = COPY M1", "\nAUTO::check { COPY M1 }",
                              " LAYOUT PRIMARY Top", "\nM1 AND M2"):
                with self.subTest(stmt=stmt, following=following):
                    tree, _ = self.trees(stmt + following)
                    node, kept = tree.statements
                    self.assertEqual(node.source_text, stmt)
                    self.assertEqual(kept.source_text, following.lstrip())

    def assert_recovery(self, stmt, following):
        src = stmt + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree = parse(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertIn("[directive:LAYOUT ->", error.message)
        self.assertEqual(error.source_text, stmt)
        self.assertEqual(kept.source_text, following.lstrip())
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_inputs_preserve_definitions_and_operations(self):
        for stmt in (CIRCLE, SAMPLE, SAMPLE + "\nDEVIATION", SAMPLE + " EDGELENGTH"):
            with self.subTest(stmt=stmt):
                self.check(stmt, "validation.parse_error", "")
            for following in (" AUTO = COPY M1", "\nDEVIATION::wire = COPY M1", " EDGELENGTH { COPY M1 }",
                              "\nLAYOUT PRIMARY Top", "\n1 AND M2", "\n(1) AND M2"):
                with self.subTest(stmt=stmt, following=following):
                    self.assert_recovery(stmt, following)

    def test_bad_choices_repeated_clauses_and_extra_fields(self):
        for head, tails in (
            (CIRCLE, ('"AUTO"', "AUTO::name", "count", "AUTO AUTO", "AUTO\n6", "8 9", "8 + 1",
                      "8\nAUTO", "8 [x=2]")),
            (SAMPLE, ("AUTO", "0.5", "DEVIATION::name 1", "EDGELENGTH distance", 'DEVIATION "0.2"',
                      "EDGELENGTH -", "DEVIATION EDGELENGTH 1", "DEVIATION 1 DEVIATION 2",
                      "EDGELENGTH 1\nDEVIATION\n0.5", "DEVIATION 1 extra", "EDGELENGTH 1 2",
                      "EDGELENGTH (1 + 2)", "DEVIATION (0.1")),
        ):
            for tail in tails:
                with self.subTest(head=head, tail=tail):
                    self.assert_recovery(head + " " + tail, "\nKeep = COPY M1")
