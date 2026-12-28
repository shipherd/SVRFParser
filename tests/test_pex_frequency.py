"""PEX fracture layer selectors, frequency values and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX FRACTURE"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.pex.duplicate_frequency"
SYNTAX = "validation.parse_error"


class PexFrequencyTests(CrossParserChecks):
    def test_fields_and_spans(self):
        for layers, number in (
            ([], "7.375e+6"),
            (["RouteTop"], "+.625E9"),
            (["Core::Wire", "deck:8", '"Thin Film"', 'layer::"Edge B"'], "4.75e-3"),
            (["Frequency::cal", '"FREQUENCY"'], "12500"),
        ):
            for gap in (" ", " // wrap\r\n "):
                with self.subTest(layers=layers, gap=gap):
                    body = gap.join(["pex", "fracture", *layers, "fReQuEnCy", number])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    *names, option = node.arguments
                    for field, raw in zip(names, layers, strict=True):
                        self.assertEqual(field.source_text, raw)
                        if raw.startswith('"'):
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertEqual(field.value, raw[1:-1])
                        else:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual(field.name, raw)
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.source_text), ("FREQUENCY", "fReQuEnCy" + gap + number))
                    value, = option.arguments
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual((value.value, value.source_text), (float(number), number))

    def test_physical_and_calibrated_names(self):
        src = ("LAYER Ridge 23\nLAYER Notch 24\nPEX MAP ProfileA Ridge Notch\n"
               + HEAD + " Ridge FREQUENCY 23.5e7\n" + HEAD + " ProfileB FREQUENCY 3.2e8")
        self.trees(src)
        self.check(src)

    def test_positive_hertz_and_nonempty_selectors(self):
        for number in ("0", "-.25e+2", "0.0e-5", "(-12)"):
            with self.subTest(number=number):
                src = HEAD + " Outer FREQUENCY\n" + number
                self.trees(src)
                self.check(src, INVALID, number.strip("()"))
        self.check(HEAD + ' "" FREQUENCY 1.125e7', INVALID, '""')

    def test_distinct_default_and_layer_settings(self):
        default = HEAD + " FREQUENCY 6.875e8"
        layers = HEAD + ' Coat::a "Red Wire" FREQUENCY 4e7'
        for a, b in ((default, layers), (layers, default)):
            src = a + " " + b
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [a, b])
            self.check(src)
        second = HEAD + " FREQUENCY 7.4e8"
        self.check(default + "\n" + second, DUPLICATE, second)
        for name in ("coat::A", '"red wire"'):
            self.check(layers + "\n" + HEAD + " Other " + name + " FREQUENCY 2.1e7", DUPLICATE, name)
        self.check(HEAD + ' Top "top" FREQUENCY 3e5', DUPLICATE, '"top"')

    def test_conditional_overlap(self):
        a = HEAD + " traceA FREQUENCY 7.5e4"
        b = HEAD + " TraceA TraceB FREQUENCY 9e5"
        src = "#IFDEF modeX\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + a, DUPLICATE, "traceA")
        self.check("#IFDEF modeX\n" + a + "\n#ENDIF\n" + b, DUPLICATE, "TraceA",
                   strict=False, severity="warning")

    def test_following_statements(self):
        body = HEAD + " Foil FREQUENCY 2.625E8"
        for following in ("FREQUENCY = COPY Foil", "Frequency::a = COPY Foil", "Foil AND EdgeB",
                          "FREQUENCY { COPY Foil }", "LAYER NewLayer 18", "PEX MAGNIFY 1.25"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    tree, _ = self.trees(body + gap + following)
                    directive, kept = tree.statements
                    self.assertEqual((directive.source_text, kept.source_text), (body, following))

    def test_malformed_fields(self):
        for suffix, site in (
            ("", ""), (" Film", ""), (" FREQUENCY", ""), (" Film FREQUENCY\n+", "+"),
            (" 17 FREQUENCY 3e6", "17"), (" Film,Via FREQUENCY 3e6", ","),
            (" Film 4e5", "4e5"), (' FREQUENCY "9e4"', '"9e4"'), (" FREQUENCY rate", "rate"),
            (" FREQUENCY 3GHz", "3GHz"), (" FREQUENCY 12.7 MHz", "MHz"),
            (" FREQUENCY 4e6\nHz", "Hz"), (" FREQUENCY 8e5 + 7", "+"),
            (" FREQUENCY 2e6\n3e6", "3e6"), (" FREQUENCY 2e6\nFREQUENCY 3e6", "FREQUENCY"),
            (" FREQUENCY (4e8", ""), (" FREQUENCY [ local = 12 ]", "["),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, SYNTAX, site)

    def test_recovery_preserves_next_statement(self):
        for suffix in ("", " Foil", " Foil FREQUENCY", " FREQUENCY 3e4\nFREQUENCY\n8e5",
                       " FREQUENCY bad", " FREQUENCY [ inner = 7 ]", " FREQUENCY 7e5 extra"):
            for following in ("FREQUENCY = COPY Foil", "New::Track = COPY Foil", "RuleA { COPY Foil }",
                              "LAYER NextA 7", "1 AND Foil", HEAD + " Lower FREQUENCY 1.25e7"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, following=following, gap=gap):
                        self.assert_recovery(HEAD + suffix, gap, following)

    def test_dangling_qualifier(self):
        following = "Kept = COPY SourceA"
        for layer in ("Foil::", "Frequency:cal:", '"Film"::'):
            body = HEAD + " " + layer
            self.check(body + "\n" + following, SYNTAX, "::" if layer.endswith("::") else ":")
            self.assert_recovery(body, "\n", following)
        for suffix in (" FREQUENCY Bad::", " FREQUENCY 3e7 Bad::field:"):
            self.assert_recovery(HEAD + suffix, "\n", following)

    def assert_recovery(self, body, gap, following):
        src = body + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            left, right = root["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)),
                             (type(kept).__name__, (len(body + gap), len(src))))
