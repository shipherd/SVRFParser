"""Pin selectors, layer resolution, and exact PEX EXTRACT boundaries."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


HEAD = "PEX EXTRACT BULK"
SYNTAX = "validation.parse_error"
UNDEFINED = "semantic.reference.undefined"


class PexExtractBulkTests(CrossParserChecks):
    def test_mixed_selectors_and_spans(self):
        body = ('pex\nextract bulk\n:TapA : TapB\nDeck::Well // split\n'
                ':\n"Pin C" "Deep Well" :Bank::TapD Via:8\nideal')
        src = 'LAYER Deck::Well 31\nLAYER "Deep Well" 32\nLAYER Via:8 33\n  ' + body
        self.check(src)
        tree, _ = self.trees(src)
        node = tree.statements[-1]
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual((node.start_offset, node.end_offset), (src.index(body), len(src)))
        first, second, layer, third, quoted, fourth, numbered, end = node.arguments
        for field, raw, name in (
            (first, ":TapA", ast.TraceName("TapA")),
            (second, ": TapB", ast.TraceName("TapB")),
            (third, ':\n"Pin C"', ast.StringLiteral("Pin C")),
            (fourth, ":Bank::TapD", ast.TraceName("Bank::TapD")),
        ):
            self.assertIsInstance(field, ast.GeometryOption)
            self.assertEqual((field.kind, field.source_text), (":", raw))
            value, = field.arguments
            self.assertTrue(value.structurally_equal(name))
            self.assertEqual(value.source_text, raw[1:].lstrip())
        self.assertIsInstance(layer, ast.LayerRef)
        self.assertEqual((layer.name, layer.source_text), ("DECK::WELL", "Deck::Well"))
        self.assertIsInstance(quoted, ast.StringLiteral)
        self.assertEqual(quoted.value, "Deep Well")
        self.assertEqual((numbered.name, numbered.source_text), ("VIA:8", "Via:8"))
        self.assertEqual((end.kind, end.arguments, end.source_text), ("IDEAL", [], "ideal"))

    def test_qualified_and_quoted_selectors(self):
        body = HEAD + ' ideal :: Well :all :"IDEAL" "ALL" :Layer::Tap Pex::"Deep A" IDEAL'
        src = body + '\nLAYER ideal::Well 11\nLAYER "ALL" 12\nLAYER Pex::"Deep A" 13'
        self.check(src)
        tree, _ = self.trees(src)
        a, b, c, d, e, f, _ = tree.statements[0].arguments
        self.assertEqual((a.name, d.value, f.name), ("IDEAL::WELL", "ALL", "PEX::Deep A"))
        self.assertEqual((b.arguments[0].name, c.arguments[0].value, e.arguments[0].name),
                         ("all", "IDEAL", "Layer::Tap"))

    def test_layer_references_only(self):
        self.check(HEAD + " :Unbound IDEAL\n" + HEAD + " :Unbound IDEAL")
        for name in ("NeverSet", '"Unknown Well"', "Area::Missing"):
            with self.subTest(name=name):
                src = HEAD + " :PinX " + name + " :PinY IDEAL"
                self.check(src, UNDEFINED, name, strict=False, severity="warning")
                self.check(src, UNDEFINED, name)
        for selector in ('""', ':""'):
            self.check(HEAD + " " + selector + " IDEAL", "semantic.directive.invalid_value", '""')

    def test_deprecated_all(self):
        src = HEAD + " all ideal"
        tree, _ = self.trees(src)
        self.assertEqual([arg.kind for arg in tree.statements[0].arguments], ["ALL", "IDEAL"])
        self.check(src, "semantic.pex.deprecated_bulk_all", "all", strict=False, severity="warning")
        self.check(src, "semantic.pex.deprecated_bulk_all", "all")

    def test_adjacent_statements(self):
        body = HEAD + " :PinA IDEAL"
        for following in ("IDEAL = COPY BaseA", "Pex::Out = COPY BaseA", "ALL { COPY BaseA }",
                          "BaseA AND BaseA", "AND BaseA BaseA", "(BaseA AND BaseA) OR BaseA",
                          "LAYER More 19", HEAD + " BaseA IDEAL",
                          "PEX EXTRACT ENCLOSURE DXDY", "PEX EXTRACT SINGLE BIN NO",
                          "PEX EXTRACT TEMPERATURE 26", "PEX EXTRACT CGATE YES",
                          "PEX EXTRACT REMOVE PDB YES", "PEX EXTRACT PHOTONIC_LAYER FLOAT"):
            for sep in (" ", "\n"):
                with self.subTest(following=following, sep=sep):
                    src = "LAYER BaseA 18\n" + body + sep + following
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, kept = tree.statements[-2:]
                    self.assertEqual((node.source_text, kept.source_text), (body, following))
                    if following.startswith("PEX"):
                        self.assertEqual(kept.keywords == HEAD.split(), following.startswith(HEAD))
                        self.assertTrue(kept.structurally_equal(parse(following, strict=True).statements[0]))

    def assert_recovery(self, prefix, site, tail):
        src = prefix + tail
        self.check(src, SYNTAX, site)
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((kept.start_offset, kept.source_text), (len(src) - len(tail.strip()), tail.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_fields_preserve_next_statement(self):
        for suffix in ("", " :Tap", " BaseA", " :", " BaseA\n:"):
            prefix = HEAD + suffix
            self.check(prefix, SYNTAX)
            for tail, site in ((" NextA = COPY BaseA", "NextA"), ("\nIdeal::Out = COPY BaseA", "Ideal"),
                               (" IDEAL = COPY BaseA", "IDEAL"), ("\nGuardA { COPY BaseA }", "GuardA"),
                               ("\nBaseA AND BaseB", "BaseA"), (" (BaseA) AND BaseB", "("),
                               (" PEX EXTRACT SINGLE BIN YES", "PEX")):
                with self.subTest(suffix=suffix, tail=tail):
                    self.assert_recovery(prefix, site, tail)

    def test_recovery_keeps_qualified_names_and_terminator_in_bad_statement(self):
        for suffix, site in (("ALL Bank::Layer IDEAL", "Bank"),
                             ("ALL Bank:Copy IDEAL", "Bank"),
                             (":Tap IDEAL Bank::Layer", "Bank")):
            with self.subTest(suffix=suffix):
                self.assert_recovery(HEAD + " " + suffix, site, "\nNextA = COPY BaseA")
        for suffix, site in ((":Tap ALL IDEAL", "ALL"), ("ALL :Tap IDEAL", ":"), (": IDEAL", "IDEAL")):
            with self.subTest(suffix=suffix):
                self.assert_recovery(HEAD + " " + suffix, site, " AND BaseA BaseB")

    def test_attached_pin_is_not_an_infix_operand(self):
        for pin in (":TapA", ":Bank::TapA", ':"Tap A"'):
            with self.subTest(pin=pin):
                self.assert_recovery(HEAD + " " + pin, "AND", " AND BaseA BaseB")
        self.assert_recovery(HEAD + " :PinA IDEAL :Extra", ":", " AND BaseA BaseB")
        self.assert_recovery(HEAD + " :", "BaseA", " BaseA AND BaseB")

    def test_malformed_fields(self):
        for suffix, site in (
            ("IDEAL", "IDEAL"), (": IDEAL", "IDEAL"), ("::Tap IDEAL", "::"),
            ("12 IDEAL", "12"), (":42 IDEAL", "42"), ("(BaseA) IDEAL", "("),
            ("BaseA,\n:Tap IDEAL", ","), (":PinA\nALL IDEAL", "ALL"), ("ALL WellA IDEAL", "WellA"),
            ("ALL ALL IDEAL", "ALL"), ("WellA IDEAL IDEAL", "IDEAL"), ("WellA IDEAL\n:Other", ":"),
            (":PinA IDEAL stray", "stray"), ("WellA [ Aux = 3 ]\nIDEAL", "["),
            ("ns::", "::"), (":Tap:", ":"), ("WellA\n:Bank::\nIDEAL", "::"),
        ):
            with self.subTest(suffix=suffix):
                self.assert_recovery(HEAD + " " + suffix, site, "\nNextA = COPY BaseA")
        self.assert_recovery(HEAD + " :Pin IDEAL extra", "extra", " NextA = COPY BaseA")
        for prefix in ("Deck::Base :", ":Bank::Tap\n:", "Via:8 :"):
            self.assert_recovery(HEAD + " " + prefix, "NextA", " NextA = COPY BaseA")
