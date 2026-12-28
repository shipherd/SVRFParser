"""Calibrated direction selectors, target ownership and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_bias
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX BIAS PREFERRED DIRECTION"
DUPLICATE = "semantic.pex.duplicate_bias_direction"
SYNTAX = "validation.parse_error"


class PexBiasTests(CrossParserChecks):
    def test_located_options_and_names(self):
        gap = " // wrap\r\n  "
        for mode, ref, dest in (
            ("hOrizontal", "", "RouteThin"),
            ("VeRTical", "", '"Top Side"'),
            ("reference", "Shade", "Foil:7"),
            ("Reference", 'Horizontal::"Wire A"', "Layer::Vertical"),
            ("rEfeRence", '"Vertical"', '"Reference"'),
            ("REFERENCE", '"Coat A"::5', "Reference::Film"),
        ):
            with self.subTest(ref=ref, dest=dest):
                option_text = mode + (" /* source */" + gap + ref if ref else "")
                body = gap.join(["pEx", "Bias", "PREFERRED", "direction", option_text, dest])
                src = "  " + body + " // end"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2 + len(body), body))
                option, target = node.arguments
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text), (mode.upper(), option_text))
                start = src.index(option_text)
                self.assertEqual((option.start_offset, option.end_offset), (start, start + len(option_text)))
                names = [*option.arguments, target]
                self.assertEqual(list(pex_bias.fields(node)), [("literal", arg) for arg in names])
                contexts = annotate_expression_contexts(tree)
                for arg, raw in zip(names, filter(None, (ref, dest)), strict=True):
                    position = src.index(raw, start)
                    self.assertEqual((arg.start_offset, arg.end_offset), (position, position + len(raw)))
                    if raw.startswith('"') and raw.endswith('"'):
                        self.assertIsInstance(arg, ast.StringLiteral)
                        self.assertEqual(arg.value, raw[1:-1])
                        self.assertEqual(contexts.semantic_context_for(arg), "literal")
                    else:
                        self.assertIsInstance(arg, ast.TraceName)
                        self.assertEqual(arg.name, raw)

    def test_only_targets_own_directions(self):
        source = HEAD + " VERTICAL Film"
        refs = HEAD + " REFERENCE Film CapA\n" + HEAD + " REFERENCE Film CapB"
        for src in (refs, source + "\n" + refs, refs + "\n" + source,
                    refs + "\nPEX EXTRACT ENCLOSURE PREFERRED", source + "\nPEX MAP Film WireA"):
            self.trees(src)
            self.check(src)
        for other, site in (("VERTICAL Film", "Film"), ('HORIZONTAL "film"', '"film"'),
                            ("REFERENCE Surface FILM", "FILM")):
            self.check(source + "\n" + HEAD + " " + other, DUPLICATE, site, strict=False)
        self.check(refs + "\n" + HEAD + " HORIZONTAL capa", DUPLICATE, "capa")
        self.check(refs + "\n" + HEAD + " REFERENCE Other CapB", DUPLICATE, "CapB")

    def test_conditional_settings(self):
        a = HEAD + " HORIZONTAL GroupA::Foil"
        b = HEAD + " REFERENCE Other groupa::foil"
        branches = "#IFDEF Side\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.check(branches)
        self.check(branches + "\n" + a, DUPLICATE, "GroupA::Foil", strict=False)
        partial = "#IFDEF Side\n" + a + "\n#ENDIF\n" + b
        self.check(partial, DUPLICATE, "groupa::foil", strict=False, severity="warning")
        self.check(partial, DUPLICATE, "groupa::foil")

    def test_empty_names(self):
        for suffix in ('VERTICAL ""', 'REFERENCE "" Dest', 'REFERENCE Orig ""'):
            self.check(HEAD + " " + suffix, "semantic.directive.invalid_value", '""')

    def test_statement_boundaries(self):
        for suffix in (" VERTICAL Foil", ' REFERENCE BaseCoat "Side A"', " HORIZONTAL Route::5"):
            body = HEAD + suffix
            for tail in ("Vertical = COPY WireA", "Reference::A = COPY WireA", "Horizontal { COPY WireA }",
                         "WireA AND WireB", "(WireA) AND WireB", "AND WireA WireB",
                         "PEX MARKER Foil MASK", "LAYER NewA 23", HEAD + " HORIZONTAL Coat"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, gap=gap, tail=tail):
                        tree, _ = self.trees(body + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [body, tail])

    def test_malformed_fields(self):
        for suffix, site in (
            ("", ""), (" HORIZONTAL", ""), (" VERTICAL", ""), (" REFERENCE", ""), (" REFERENCE BaseCoat", ""),
            (" Along Foil", "Along"), (' "VERTICAL" Foil', '"VERTICAL"'), (" VERTICAL::A Foil", "VERTICAL"),
            (" HORIZONTAL VERTICAL Foil", "VERTICAL"), (" REFERENCE HORIZONTAL Dest", "HORIZONTAL"),
            (" REFERENCE Orig REFERENCE", "REFERENCE"), (" HORIZONTAL 41", "41"), (" REFERENCE 11 Dest", "11"),
            (" REFERENCE Orig (Dest)", "("), (" VERTICAL Foil Extra", "Extra"), (" HORIZONTAL Foil\nVERTICAL", "VERTICAL"),
            (" VERTICAL Foil (Tail) BY 3", "("),
            (" REFERENCE Orig Dest + Tail", "+"), (" VERTICAL Foil?", "Foil?"), (" REFERENCE Bad::", "::"),
            (" REFERENCE Orig Dest:", ":"), (' HORIZONTAL "Open', '"Open'), (' VERTICAL ns::"Open', '"Open'),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, SYNTAX, site)

    def test_unclosed_bracket(self):
        self.assert_recovery(HEAD + " REFERENCE [ tmp = 1", "\n", "LAYER NextA 33", "[")

    def test_recovery(self):
        for suffix, tail, site in (
            ("", "Horizontal = COPY Foil", "Horizontal"),
            (" VERTICAL", "Reference::A = COPY Foil", "Reference"),
            (" REFERENCE", "Horizontal { COPY Foil }", "Horizontal"),
            (" REFERENCE Orig", "WireA AND WireB", "WireA"),
            (" HORIZONTAL", "(WireA) AND WireB", "("),
            (" REFERENCE Orig", HEAD + " VERTICAL Film", "PEX"),
            (" REFERENCE Bad::", "NextA = COPY WireA", "::"),
            (" VERTICAL Part:", "LAYER NextA 33", ":"),
            (" REFERENCE Orig Dest [ tmp = 1 ]", "NextA = COPY Foil", "["),
            (" VERTICAL Coat\nExtra", "PEX MARKER Foil MASK", "Extra"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(suffix=suffix, tail=tail, gap=gap):
                    self.assert_recovery(HEAD + suffix, gap, tail, site)

    def assert_recovery(self, body, gap, tail, site):
        src = body + gap + tail
        self.check(src, SYNTAX, site)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(body + gap), len(src))))
