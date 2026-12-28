"""Operand ownership and validation for PEX netlist pin unshorting."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX NETLIST UNSHORT DEVICE PINS"
SHAPE = "semantic.directive.argument_shape"
INVALID = "semantic.directive.invalid_value"


class PexUnshortTests(CrossParserChecks):
    def test_switch_and_resistance_sites(self):
        for gap in (" ", " // wrap\r\n  "):
            prefix = gap.join(HEAD.lower().split()) + gap
            for raw in ("nO", "7", ".125", "6.25E-3"):
                with self.subTest(gap=gap, raw=raw):
                    src = prefix + raw
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (HEAD.split(), src))
                    field, = node.arguments
                    self.assertEqual((field.start_offset, field.end_offset), (len(prefix), len(src)))
                    self.assertEqual(field.source_text, raw)
                    if raw == "nO":
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments), ("NO", []))
                    else:
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual(field.value, float(raw))

    def test_scalar_role_and_spelling(self):
        prefix = "VARIABLE No::Gain .25\n" + HEAD + " "
        raw = "no::GaIn"
        src = prefix + raw + "\n* 2"
        tree, _ = self.trees(src)
        self.check(src)
        value, = tree.statements[-1].arguments
        self.assertIsInstance(value, ast.BinaryOp)
        self.assertEqual((value.op, value.source_text), ("*", raw + "\n* 2"))
        self.assertIsInstance(value.left, ast.LayerRef)
        self.assertEqual((value.left.name, value.left.source_text), ("NO::GAIN", raw))
        self.assertEqual(SvrfPrinter().emit(value.left), raw)
        self.assertEqual(value.right.value, 2)
        self.check(HEAD + " notSet", "semantic.reference.scalar_undefined", "notSet")
        self.check(HEAD + " late\nVARIABLE Late 4", "semantic.variable.before_definition", "late")
        self.check(HEAD + " 3 / 0", "semantic.numeric.domain", "3 / 0")
        self.check(HEAD + " +.25")

    def test_arity_and_positive_domain(self):
        for suffix in ("", " NO 3", " .1 NO", " NO\nNO", " 2 4"):
            with self.subTest(suffix=suffix):
                row = HEAD + suffix
                self.trees(row)
                self.check(row, SHAPE, row)
        for raw in ("YES", "0", "-.25", "1e999", "(1 - 2)", "rVal", "rVal * 4"):
            with self.subTest(raw=raw):
                src = "VARIABLE rVal 0\n" + HEAD + " " + raw
                self.check(src, INVALID, raw)
                self.check(src, INVALID, raw, strict=False)

    def test_statement_boundaries(self):
        prefix = "LAYER Track 1\nLAYER Gate 2\n"
        for suffix in ("", " nO", " .75"):
            row = HEAD + suffix
            for following in ("NO = COPY Track", "NO::next { COPY Gate }", "Track AND Gate",
                              "(Track) AND Gate", "LAYER Keep 7", "PEX NETLIST POSITION FILE Mixed.Out"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = prefix + row + gap + following
                        tree, _ = self.trees(src)
                        self.check(src, None if suffix else SHAPE, row)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))

    def test_netlist_path_is_not_a_subcommand(self):
        for raw in ("UnShort", "UnShort/Run.Net", '"UnShort Device Pins"'):
            with self.subTest(raw=raw):
                src = "PEX NETLIST " + raw + " DSPF LAYOUTNAMES"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.keywords, ["PEX", "NETLIST"])
                path = node.arguments[0]
                self.assertEqual(path.source_text, raw)
                self.assertEqual(SvrfPrinter().emit(path), raw)

    def test_recovery(self):
        for bad, token, kept, kind in (
            (HEAD + ' "NO"', '"NO"', "Keep = COPY Track", "LayerAssignment"),
            (HEAD + ' ".2"', '".2"', "Track AND Gate", "BinaryOp"),
            (HEAD + " (NO)", "(", "LAYER Keep 7", "LayerDef"),
            (HEAD + ' (1 + "Gain")', "(", "LAYER Keep 7", "LayerDef"),
            (HEAD + " [bad = 3]", "[", "Keep { COPY Track }", "RuleCheckBlock"),
            (HEAD + " 3\n+", "3", "LAYER Keep 7", "LayerDef"),
            (HEAD + " gain::", "::", "Keep = COPY Track", "LayerAssignment"),
            (HEAD.removesuffix(" PINS"), "PINS", "PINS = COPY Track", "LayerAssignment"),
        ):
            gap = "\n" if bad.endswith("::") else " "
            src = bad + gap + kept
            with self.subTest(bad=bad, kept=kept):
                self.check(src, "validation.parse_error", token)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                 [("parser.parse_error", src.rindex(token), src.rindex(token) + len(token))])
                roots = [tree.to_dict()]
                if os.getenv("SVRF_NATIVE_EXE"):
                    roots.append(json.loads(self.native(src, "--ast", "--spans")))
                for root in roots:
                    error, following = root["statements"]
                    self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
                    self.assertEqual((following["type"], offsets(following)), (kind, (len(bad + gap), len(src))))
