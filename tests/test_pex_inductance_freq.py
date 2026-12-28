"""Inductance setting roles, scalar bounds and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_inductance_freq
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


BASE = "PEX INDUCTANCE"
TIME = BASE + " SWITCH TIME"
SOURCE = 'SOURCE PATH "circuit.spi"\nSOURCE PRIMARY Core'
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"
NEEDS_SOURCE = "semantic.pex.inductance_source"


class PexInductanceFreqTests(CrossParserChecks):
    def test_exact_heads_and_wrapped_fields(self):
        self.assertEqual(set(pex_inductance_freq.HEADS), {tuple(h.split()) for h in (BASE, TIME)})
        for command, fields in (
            (BASE, ("frequency", "7.25e6")),
            (BASE, ("Maximum", "Frequency", ".625")),
            (TIME, ("8.25e-13",)),
            (BASE, ("Lane::Out", "frequency", "3.75e5")),
            (BASE, ("layoutNames", "Switch:Pin", "MAXIMUM", "Frequency", "280")),
            (BASE, ("Frequency::Out", "switch time", "7.2e-9")),
            (BASE, ("LayoutNames", '"MAXIMUM"', "Switch Time", "9e-14")),
        ):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(command=command, fields=fields, gap=gap):
                    parts = [field.replace(" ", gap) for field in fields]
                    src = gap.join([*command.lower().split(), *parts])
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    for field, part, value in zip(fields, parts, node.arguments, strict=True):
                        self.assertEqual(value.source_text, part)
                        if field == fields[-1]:
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(field))
                        elif ":" in field:
                            self.assertIsInstance(value, ast.TraceName)
                            self.assertEqual(value.name, field)
                        elif field.startswith('"'):
                            self.assertIsInstance(value, ast.StringLiteral)
                            self.assertEqual(value.value, field[1:-1])
                        else:
                            self.assertIsInstance(value, ast.GeometryOption)
                            self.assertEqual((value.kind, value.arguments), (field.upper(), []))

    def test_net_names_are_literal(self):
        for name in ("LayoutNames::Bin", "Layer::Spur", "Maximum::Clk", "Feed/A-1", "18", '"Mode"', '"Data Bit"'):
            with self.subTest(name=name):
                src = BASE + " " + name + " FREQUENCY 6.52e8"
                tree, _ = self.trees(src)
                self.check(src)
                net = tree.statements[0].arguments[0]
                self.assertEqual(net.source_text, name)
                self.assertIsInstance(net, ast.StringLiteral if name.startswith('"') else ast.TraceName)
        self.check(BASE + ' LAYOUTNAMES "" SWITCH TIME 5e-13', INVALID, '""')

    def test_positive_scalars(self):
        for prefix in (BASE + " FREQUENCY", BASE + " MAXIMUM FREQUENCY", TIME,
                       BASE + " Coil MAXIMUM FREQUENCY", BASE + " LAYOUTNAMES Coil SWITCH TIME"):
            with self.subTest(prefix=prefix):
                src = "VARIABLE Time::Pulse 6.1e-10\n" + prefix + "\nTime::Pulse / 2"
                tree, _ = self.trees(src)
                self.check(src)
                expression = tree.statements[1].arguments[-1]
                self.assertIsInstance(expression, ast.BinaryOp)
                self.assertEqual(expression.left.name, "TIME::PULSE")
                for field in ("0", "-2.5e-11", "(3 - 4)", "Time::Pulse"):
                    src = "VARIABLE Time::Pulse 0\n" + prefix + " " + field
                    self.trees(src)
                    self.check(src, INVALID, field)
                    self.check(src, INVALID, field, strict=False)
                self.check(prefix + " unknownDelay", "semantic.reference.scalar_undefined", "unknownDelay")
                self.check(prefix + " 3 / 0", "semantic.numeric.domain", "3 / 0")

    def test_source_settings_in_either_order(self):
        for clause in ("FREQUENCY 3e8", "MAXIMUM FREQUENCY 4e6", "SWITCH TIME 5e-12"):
            row = BASE + ' SOURCENAMES "Pulse Net" ' + clause
            with self.subTest(clause=clause):
                for src in (SOURCE + "\n" + row, row + "\n" + SOURCE):
                    self.trees(src)
                    self.check(src)
                for other in ("", *SOURCE.splitlines()):
                    self.check(row + "\n" + other, NEEDS_SOURCE, "SOURCENAMES")
                conditional = "#IFDEF SelectA\n" + SOURCE + "\n#ENDIF\n" + row
                self.check(conditional, NEEDS_SOURCE, "SOURCENAMES", strict=False, severity="warning")
                self.check(conditional, NEEDS_SOURCE, "SOURCENAMES")
                self.check("#IFDEF SelectA\n" + SOURCE + "\n" + row + "\n#ENDIF")

    def test_adjacent_statements(self):
        for row in (BASE + " FREQUENCY 7", TIME + " 8e-13", BASE + " Bus::Tap SWITCH TIME .93"):
            for tail in ("FREQUENCY = COPY 3", "TIME::Result = COPY 4", "Switch { COPY 5 }",
                         "1 AND 2", "LAYER Remain 29", BASE + " MAXIMUM FREQUENCY 19", TIME + " 4e-11"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))

    def test_neighboring_heads_keep_their_own_grammar(self):
        first = BASE + " FREQUENCY 7"
        for tail in (BASE + " MODE LOOP", BASE + " VICTIM LAYOUTNAMES Core::Bus"):
            with self.subTest(tail=tail):
                src = first + " " + tail
                tree, _ = self.trees(src)
                self.check(src)
                setting, other = tree.statements
                self.assertEqual((setting.source_text, other.source_text), (first, tail))
                self.assertNotIn(tuple(other.keywords), pex_inductance_freq.HEADS)

    def test_missing_and_malformed(self):
        for suffix in ("", " LAYER Kept 2", "\nFrequency = COPY 7"):
            src = TIME + suffix
            tree, _ = self.trees(src)
            self.assertEqual(tree.statements[0].arguments, [])
            self.check(src, "semantic.directive.missing_argument", TIME)
        for tail in ("", " MAXIMUM", " FREQUENCY", " LAYOUTNAMES", " Bus", " Bus SWITCH", " Bus SWITCH TIME"):
            self.check(BASE + tail, SYNTAX, "")
        for fields, site in (
            ("MAXIMUM SWITCH TIME 2", "SWITCH"), ("MAXIMUM MAXIMUM FREQUENCY 2", "MAXIMUM"),
            ("LAYOUTNAMES FREQUENCY 8", "FREQUENCY"), ("SOURCENAMES SWITCH TIME 2", "SWITCH"),
            ("SOURCENAMES LAYOUTNAMES Bus FREQUENCY 6", "LAYOUTNAMES"),
            ("Wire Wire2 FREQUENCY 20", "Wire2"), ("Wire MAXIMUM SWITCH TIME 3", "SWITCH"),
            ("Wire SWITCH 8", "8"), ("Wire TIME 6", "TIME"), ("FREQUENCY MAXIMUM 2", "MAXIMUM"),
            ("FREQUENCY 5\nFREQUENCY 9", "FREQUENCY"), ("FREQUENCY 5 6", "6"),
            ('SWITCH TIME "2"', '"2"'), ("SWITCH TIME (MAXIMUM)", "("),
            ("SWITCH TIME 6 extra", "extra"), ("Wire SWITCH TIME 1\nMAXIMUM FREQUENCY 9", "MAXIMUM"),
        ):
            with self.subTest(fields=fields):
                self.check(BASE + " " + fields, SYNTAX, site)

    def test_recovery_preserves_next_statement(self):
        for fields in ("MAXIMUM", "FREQUENCY", "LAYOUTNAMES", "A SWITCH", "A SWITCH TIME",
                       "SWITCH TIME 7 extra", "FREQUENCY 1\nMAXIMUM\nFREQUENCY\n2",
                       "FREQUENCY 9\nLAYOUTNAMES\nSignal\nFREQUENCY\n3",
                       "A MAXIMUM\nSWITCH TIME 8", "FREQUENCY [ Bad = COPY 1 ]", "FREQUENCY (2 +"):
            for tail in ("TIME = COPY 1", "Maximum::Kept = COPY 1", "Frequency { COPY 2 }",
                         "LAYER Nonstop 27", "1 AND 2", TIME + " 3e-10"):
                for gap in (" ", "\n"):
                    with self.subTest(fields=fields, tail=tail, gap=gap):
                        self.assert_recovery(BASE + " " + fields, gap, tail)
        for fields in ("FREQUENCY Time::", "LAYOUTNAMES Clock:Pin::", "Bus SWITCH TIME Rise:"):
            self.assert_recovery(BASE + " " + fields, "\n", "Kept = COPY 1")
        for tail in ("TIME = COPY 1", "Time::Wire = COPY 1", "TIME { COPY 1 }", "Time::Wire { COPY 1 }"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    self.assert_recovery(BASE + " SWITCH", gap, tail)

    def assert_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            error, kept_node = root["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((kept_node["type"], offsets(kept_node)),
                             (type(kept).__name__, (len(bad + gap), len(src))))
