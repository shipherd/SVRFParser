"""Sensitivity clauses, field locations and recovery in both parsers."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX SENSITIVITY"
SYNTAX = "validation.parse_error"
SHAPE = "semantic.directive.argument_shape"
INVALID = "semantic.directive.invalid_value"


class PexSensitivityTests(CrossParserChecks):
    def test_wrapped_options_and_spelling(self):
        body = ('pex\r\nsensitivity reference Corner.Fast-7\nTemperature\n'
                'Variation Type::Film Name "Side Shift"\nType mask_offset_y // offset\n'
                'Mask 3 Delta -.45e-2\nTYPE mask_offset_x NAME Delta::Right PERCENT +.07\n'
                'variation "Low Metal" type Width\nvariation Die::4')
        src = "  " + body + " // end"
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
        reference, temperature, film, metal, last = node.arguments
        self.assertEqual([a.kind for a in node.arguments],
                         ["REFERENCE", "TEMPERATURE", "VARIATION", "VARIATION", "VARIATION"])
        self.assertEqual(reference.arguments[0].name, "Corner.Fast-7")
        self.assertEqual((temperature.arguments, temperature.source_text), ([], "Temperature"))
        layer, name, y, mask, delta, x, other, percent = film.arguments
        self.assertEqual(film.source_text, body[body.index("Variation"):body.index("\nvariation")])
        self.assertEqual((layer.name, layer.source_text), ("Type::Film", "Type::Film"))
        self.assertEqual((name.kind, name.arguments[0].value), ("NAME", "Side Shift"))
        self.assertEqual((other.kind, other.arguments[0].name), ("NAME", "Delta::Right"))
        for field, raw in ((x, "mask_offset_x"), (y, "mask_offset_y")):
            parameter, = field.arguments
            self.assertEqual((field.kind, parameter.kind, parameter.source_text), ("TYPE", raw.upper(), raw))
        for field, raw in ((mask, "Mask 3"), (delta, "Delta -.45e-2"), (percent, "PERCENT +.07")):
            key, number = raw.split()
            value, = field.arguments
            self.assertIsInstance(value, ast.NumberLiteral)
            self.assertEqual((field.kind, field.source_text), (key.upper(), raw))
            self.assertEqual((value.source_text, value.value), (number, float(number)))
        self.assertEqual(metal.arguments[0].value, "Low Metal")
        selector, = last.arguments
        self.assertEqual(selector.name, "Die::4")

    def test_defaults_and_independent_types(self):
        for tail in ("on", 'reference "Nominal C" variation TraceA variation TraceB',
                     'variation "TYPE" percent .025', 'variation TraceA name "MASK" delta (-.03)',
                     "temperature variation TraceA type dielectric_constant name DieA delta .22 "
                     "type ILD percent .04 type thickness type width name Side delta 1e-4"):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.source_text, src)
                if tail == "on":
                    option, = node.arguments
                    self.assertEqual((option.kind, option.arguments, option.source_text), ("ON", [], "on"))

    def test_invalid_option_values(self):
        for tail, code, site in (
            ('REFERENCE "" VARIATION Trail', INVALID, '""'),
            ('VARIATION ""', INVALID, '""'),
            ('VARIATION Trail NAME ""', INVALID, '""'),
            ("VARIATION Trail MASK 2", SHAPE, "MASK 2"),
            ("VARIATION Trail TYPE MASK_OFFSET_X TYPE WIDTH MASK 3", SHAPE, "MASK 3"),
            ("VARIATION Trail TYPE ILD DELTA .002", SHAPE, "DELTA .002"),
            ("VARIATION Trail TYPE MASK_OFFSET_Y MASK 1.5", INVALID, "1.5"),
            ("VARIATION Trail TYPE MASK_OFFSET_X MASK -1", INVALID, "-1"),
        ):
            with self.subTest(tail=tail):
                src = HEAD + " " + tail
                self.trees(src)
                self.check(src, code, site)

    def test_neighboring_statements(self):
        for tail in ("ON", "VARIATION Film", "VARIATION Film TYPE MASK_OFFSET_Y DELTA 2"):
            body = HEAD + " " + tail
            for following in ("VARIATION = COPY Base", "NAME::New = COPY Base", "TYPE { COPY Base }",
                              "TYPE AND Base", "1 AND Base", "(Top) AND Base", "LAYER NextA 7",
                              'MASK SVDB DIRECTORY "Result.db" QUERY', HEAD + " ON"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))

    def test_invalid_clauses(self):
        for tail, site in (
            ("", ""), (" ON VARIATION WireA", "VARIATION"), (" ON.extra", "ON.extra"),
            (" REFERENCE FastA", ""), (" TEMPERATURE", ""),
            (" TEMPERATURE TEMPERATURE VARIATION WireA", "TEMPERATURE"),
            (" VARIATION", ""), (" VARIATION TYPE WIDTH", "TYPE"),
            (" VARIATION WireA TYPE", ""), (" VARIATION WireA TYPE badKind", "badKind"),
            (" VARIATION WireA TYPE WIDTH::other", "WIDTH"),
            (" VARIATION WireA NAME NAME", "NAME"), (" VARIATION WireA NAME X NAME Y", "NAME"),
            (" VARIATION WireA DELTA .1 PERCENT .2", "PERCENT"),
            (" VARIATION WireA PERCENT .2\nDELTA .1", "DELTA"),
            (" VARIATION WireA TYPE MASK_OFFSET_Y MASK", ""),
            (' VARIATION WireA PERCENT "0.2"', '"0.2"'),
            (" VARIATION WireA DELTA +", "+"), (" VARIATION WireA DELTA (.12", ""),
            (" VARIATION WireA DELTA .2 .5", ".5"),
            (" VARIATION WireA DELTA [ Local = 2 ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, SYNTAX, site)

    def test_recovery(self):
        for tail in ("REFERENCE", "VARIATION", "VARIATION Film NAME", "VARIATION Film TYPE",
                     "VARIATION Film TYPE BadParam\nPERCENT 5", "VARIATION Film DELTA [ Local = 2 ]",
                     "VARIATION Film TYPE MASK_OFFSET_X MASK", "VARIATION Film PERCENT"):
            for following in ("TYPE = COPY Base", "Variation::Thin = COPY Base", "NAME { COPY Base }",
                              "Base AND NextA", "LAYER NextA 7", 'MASK SVDB DIRECTORY "Out" QUERY', HEAD + " ON"):
                for gap in (" ", "\n"):
                    with self.subTest(tail=tail, following=following, gap=gap):
                        self.assert_recovery(HEAD + " " + tail, gap, following)
        src = HEAD + " VARIATION Trace::"
        self.check(src + "\nNextA = COPY Base", SYNTAX, "::")
        self.assert_recovery(src, "\n", "NextA = COPY Base")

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
