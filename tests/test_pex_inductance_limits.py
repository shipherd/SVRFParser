"""Numeric PEX inductance fields and their statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_inductance_limits
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


RETURNS = "PEX INDUCTANCE MAX RETURNS"
LENGTH = "PEX INDUCTANCE MINLENGTH"
RANGE = "PEX INDUCTANCE RANGE"
LIMITS = (RETURNS, LENGTH, RANGE)
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class PexInductanceLimitsTests(CrossParserChecks):
    def test_exact_heads_and_field_spans(self):
        self.assertEqual(set(pex_inductance_limits.HEADS), {tuple(s.split()) for s in LIMITS})
        for command, number in ((RETURNS, "37"), (LENGTH, ".8125"), (RANGE, "7.35e-3")):
            for gap in (" ", " // split\r\n   "):
                with self.subTest(command=command, gap=gap):
                    row = gap.join([*command.lower().split(), number])
                    src = "  " + row + " // end\n"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
                    field, = node.arguments
                    self.assertIsInstance(field, ast.NumberLiteral)
                    self.assertEqual(field.value, float(number))
                    self.assertEqual((field.start_offset, field.end_offset), (src.index(number), 2 + len(row)))

    def test_adjacent_limits_and_expressions(self):
        rows = [RETURNS + " (6 * 7)", LENGTH + " 0", RANGE + " 0", LENGTH + " +.6875", RANGE + " 7 /\n 16"]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            self.assertEqual([s.source_text for s in tree.statements], rows)
            fields = [s.arguments[0] for s in tree.statements]
            self.assertIsInstance(fields[0], ast.BinaryOp)
            self.assertIsInstance(fields[3], ast.UnaryOp)
            self.assertIsInstance(fields[4], ast.BinaryOp)

    def test_numeric_domains(self):
        for command, field in ((RETURNS, "0"), (RETURNS, "-13"), (RETURNS, "3.125"),
                               (RETURNS, "(7 / 4)"), (LENGTH, "-.03125"), (RANGE, "(2 - 11)")):
            with self.subTest(command=command, field=field):
                src = command + "\n" + field
                self.trees(src)
                self.check(src, INVALID, field)
                self.check(src, INVALID, field, strict=False)
        self.check(RANGE + " 19 / 0", "semantic.numeric.domain", "19 / 0")

    def test_scalar_references(self):
        src = "VARIABLE Pex::budget 17\n" + RETURNS + "\nPex::budget " + RANGE + " Pex::budget / 4"
        tree, _ = self.trees(src)
        self.check(src)
        _, count, distance = tree.statements
        ref, = count.arguments
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual((ref.name, ref.source_text), ("PEX::BUDGET", "Pex::budget"))
        self.assertIsInstance(distance.arguments[0], ast.BinaryOp)
        tree, _ = self.trees(LENGTH + ' Range::"Outer Edge"')
        self.assertEqual(tree.statements[0].arguments[0].name, "RANGE::Outer Edge")
        tree, _ = self.trees(RANGE + ' 3 * (Scale::"Inner Edge")')
        self.assertEqual(tree.statements[0].arguments[0].right.name, "SCALE::Inner Edge")
        for command, value in ((RETURNS, "6.25"), (LENGTH, "-8"), (RANGE, "-.25")):
            with self.subTest(command=command):
                self.check(f"VARIABLE bound {value}\n{command} bound", INVALID, "bound")
        self.check(RETURNS + " futureCount\nVARIABLE FUTURECOUNT 17",
                   "semantic.variable.before_definition", "futureCount")
        self.check(LENGTH + " unknownLimit", "semantic.reference.scalar_undefined", "unknownLimit")

    def test_following_statements(self):
        prefix = "LAYER EdgeA 53\nLAYER EdgeB 54\n"
        for command in LIMITS:
            row = command + " 29"
            for tail in ("Range = COPY EdgeA", "Layer::out = COPY EdgeB", "MinLength::rule { COPY EdgeA }",
                         "EdgeA AND EdgeB", "LAYER NextWire 55"):
                for gap in (" ", "\n"):
                    with self.subTest(command=command, tail=tail, gap=gap):
                        src = prefix + row + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, kept = tree.statements[2:]
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))
                        self.assertEqual((node.end_offset, kept.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))

    def test_missing_value_preserves_next_statement(self):
        for command in LIMITS:
            for tail in ("", " LAYER NewWire 72", "\nLAYER NewWire 72", " Range::out = COPY 17"):
                with self.subTest(command=command, tail=tail):
                    src = command + tail
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[0].arguments, [])
                    self.assertEqual(tree.statements[0].source_text, command)
                    if tail:
                        self.assertEqual(tree.statements[1].source_text, tail.strip())
                    self.check(src, MISSING, command)

    def test_malformed_fields(self):
        for command, fields, site in (
            (RETURNS, '"37"', '"37"'), (LENGTH, '(2 + "x")', "("), (RANGE, "15 , 9", ","),
            (RETURNS, "11 12", "12"), (LENGTH, "6\n.875", ".875"), (RANGE, "2.5 extra", "extra"),
            (LENGTH, "3.25 um", "um"), (RANGE, "2\nMICRONS", "MICRONS"), (RETURNS, "9 nm", "nm"),
            (LENGTH, "process::", "::"), (RANGE, "branch::leaf:", ":"),
        ):
            with self.subTest(command=command, fields=fields):
                self.check(command + " " + fields, SYNTAX, site)

    def test_recovery(self):
        for bad in (RETURNS + " 17\n13", LENGTH + " (3 +", RANGE + ' "bad"', RANGE + " 6 extra",
                    LENGTH + " 3 [ inner = COPY EdgeA ]", RETURNS + " 9\n2\n7",
                    RANGE + " 7 extra [ nested = COPY EdgeB ]"):
            for gap in (" ", "\n"):
                for tail in ("Layer::kept = COPY EdgeA", "Range { COPY EdgeB }", "LAYER EdgeC 89",
                             "1 AND EdgeB", LENGTH + " .4375"):
                    with self.subTest(bad=bad, gap=gap, tail=tail):
                        self.check_recovery(bad, gap, tail)
        for bad in (RANGE + " process::", LENGTH + " scale::limit:", RETURNS + " 33 other::",
                    RANGE + " 33::", LENGTH + ' "unclosed"::', RANGE + " 6 + scope::"):
            self.check_recovery(bad, "\n", "Keep = COPY EdgeA")

    def check_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            left, right = root["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad + gap), len(src))))
