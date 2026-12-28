"""PEX marker modes, calibrated names and per-configuration settings."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_marker
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX MARKER"
DUPLICATE = "semantic.pex.duplicate_marker"
SYNTAX = "validation.parse_error"


class PexMarkerTests(CrossParserChecks):
    def test_optional_fields(self):
        for name, mode in (("", ""), ("CoAt", ""), ("", "aNchor"), ("", "mAsk"),
                           ('"Lee"', "eXtract"), ('Mask::"Coat A"', "LeE"),
                           ("none:7", "NoNe"), ('"Side A"', "MaSk")):
            with self.subTest(name=name, mode=mode):
                body = " // wrap\r\n ".join(filter(None, ("pEx", "Marker", name, mode)))
                src = "  " + body + " // end"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                expected = []
                if name:
                    arg = ast.StringLiteral(name[1:-1]) if name.startswith('"') else ast.TraceName(name)
                    expected.append((name, arg))
                if mode:
                    expected.append((mode, ast.GeometryOption(mode.upper(), [])))
                for (role, field), (raw, want) in zip(pex_marker.fields(node), expected, strict=True):
                    self.assertEqual(role, "literal")
                    self.assertTrue(field.structurally_equal(want))
                    self.assertEqual((field.start_offset, field.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_default_and_named_overrides(self):
        default = HEAD + " ANCHOR"
        named = HEAD + " Coat"
        for first, second in ((default, named), (named, default)):
            self.check(first + " " + second + "\n" + HEAD + ' "Other" EXTRACT')
        self.check(default + "\n" + HEAD, DUPLICATE, HEAD)
        self.check(HEAD + "\n" + default, DUPLICATE, default)
        self.check(named + "\n" + HEAD + ' "coat" MASK', DUPLICATE, '"coat"', strict=False)
        self.check(named + "\n" + named, DUPLICATE, "Coat")
        self.check(HEAD + ' "" MASK', "semantic.directive.invalid_value", '""')

    def test_conditional_duplicates(self):
        a = HEAD + " Fab::Edge MASK"
        b = HEAD + " fab::edge LEE"
        branches = "#IFDEF Choice\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.check(branches)
        self.check(branches + "\n" + a, DUPLICATE, "Fab::Edge")
        partial = "#IFDEF Choice\n" + a + "\n#ENDIF\n" + b
        self.check(partial, DUPLICATE, "fab::edge", strict=False, severity="warning")
        self.check(partial, DUPLICATE, "fab::edge")

    def test_statement_boundaries(self):
        for suffix in ("", " Shade", " Shade MASK"):
            body = HEAD + suffix
            for tail in ('MASK SVDB DIRECTORY "dest"', "Mask = COPY Foil", "Lee::A = COPY Foil",
                         "Anchor { COPY Foil }", "WireA AND WireB", "(WireA) AND WireB",
                         "PEX MAP Shade WireA", "LAYER WireB 23"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        self.assertEqual([n.source_text for n in tree.statements], [body, tail])
        body = HEAD + " Shade MASK"
        tree, _ = self.trees(body + " AND WireA WireB")
        self.assertEqual([n.source_text for n in tree.statements], [body, "AND WireA WireB"])
        for tail in ("Marker = COPY Foil", "Marker::A = COPY Foil", "Marker { COPY Foil }"):
            tree, _ = self.trees("PEX " + tail)
            self.assertEqual([n.source_text for n in tree.statements], ["PEX", tail])

    def test_malformed_fields(self):
        for suffix, site in ((" 42", "42"), (" Rim Other", "Other"), (" Rim 7", "7"),
                             (" Rim MASK\nNONE", "NONE"), (" ANCHOR Rim", "Rim"),
                             (" Rim [ local = 1 ]", "["), (" Mask::", "::"), (' "Rim', '"Rim')):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, SYNTAX, site)

    def test_recovery(self):
        for suffix, tail in ((" Wire\n 77", "Mask = COPY Foil"),
                             (" Wire [ tmp = 1 ]", "LAYER NextA 23"),
                             (" Wire EXTRACT MASK", "WireA AND WireB"),
                             (" Mask::", "NextA = COPY Foil"),
                             (" Wire Bad", 'MASK SVDB DIRECTORY "dest"')):
            body = HEAD + suffix
            src = body + "\n" + tail
            tree, ds = parse_with_diagnostics(src)
            self.assertEqual([d.code for d in ds], ["parser.parse_error"])
            error, kept = tree.statements
            self.assertIsInstance(error, ast.ErrorNode)
            self.assertEqual((error.source_text, kept.source_text), (body, tail))
            if os.getenv("SVRF_NATIVE_EXE"):
                left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(body)+1, len(src))))
