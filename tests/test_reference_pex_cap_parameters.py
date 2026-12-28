"""Check complete external listings without embedding rule text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_cap_parameters
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CAP = "PEX CAPACITANCE PARAMETERS"
GATE = "PEX GATE FRINGE SINGLE"
BLOCKS = {CAP: (1, 2, 3, 4), GATE: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexCapParametersTests(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=BLOCKS))

    def check_site(self, src, node, first, last):
        start, end = first.start(), last.end()
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual((node.line, node.col), (1 + src.count("\n", 0, start), start - src.rfind("\n", 0, start)))
        self.assertEqual((node.end_line, node.end_col), (1 + src.count("\n", 0, end), end - src.rfind("\n", 0, end)))
        self.assertTrue(node.source_text == src[start:end])

    def block(self, title, index):
        src = self.pages[title][index - 1]
        tokens = [m for m in re.finditer(r"//[^\r\n]*|\S+", src) if not m[0].startswith("//")]
        head = title.split()
        self.assertTrue([t[0].upper() for t in tokens[:len(head)]] == head)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, head)
        self.assertIsNone(node.property_block)
        self.check_site(src, node, tokens[0], tokens[-1])
        return src, node, tokens[len(head):]

    def test_calibrated_limits(self):
        shapes = (("MAXWIDTH",), ("MAXSPACING",), ("MAXWIDTH", "MAXSPACING"),
                  ("MAXWIDTH", "MAXSPACING", "THICKNESS_ALIGN"))
        for index, expected in zip(BLOCKS[CAP], shapes, strict=True):
            with self.subTest(index=index):
                src, node, tokens = self.block(CAP, index)
                target, *options = node.arguments
                self.assertIsInstance(target, ast.TraceName)
                self.assertTrue(target.name == tokens[0][0])
                self.check_site(src, target, tokens[0], tokens[0])
                self.assertEqual(tuple(o.kind for o in options), expected)
                roles = [("literal", target)]
                for opt, word, token in zip(options, tokens[1::2], tokens[2::2], strict=True):
                    self.assertIsInstance(opt, ast.GeometryOption)
                    self.assertEqual(opt.kind, word[0].upper())
                    self.check_site(src, opt, word, token)
                    value, = opt.arguments
                    self.check_site(src, value, token, token)
                    if opt.kind == "THICKNESS_ALIGN":
                        self.assertGreater(opt.line, options[0].line)
                        self.assertIsInstance(value, ast.GeometryOption)
                        self.assertIn(value.kind, {"BOTTOM", "TOP"})
                        self.assertEqual((value.kind, value.arguments), (token[0].upper(), []))
                    else:
                        self.assertIsInstance(value, ast.NumberLiteral)
                        self.assertTrue(value.value == float(token[0]))
                        roles.append(("scalar", value))
                self.assertEqual(list(pex_cap_parameters.fields(node)), roles)
                self.check_diagnostics(src, [])

    def test_fringe_seeds(self):
        for index in BLOCKS[GATE]:
            with self.subTest(index=index):
                src, node, tokens = self.block(GATE, index)
                self.assertEqual(len(tokens), 2)
                for arg, token in zip(node.arguments, tokens, strict=True):
                    self.assertIsInstance(arg, ast.LayerRef)
                    self.assertTrue(arg.name == token[0].upper())
                    self.check_site(src, arg, token, token)
                self.assertEqual(list(pex_cap_parameters.fields(node)), [("layer", arg) for arg in node.arguments])
                codes = ("semantic.reference.undefined", "semantic.pex.device_seed",
                         "semantic.pex.required_mapping", "semantic.pex.lvs_layer")
                self.check_diagnostics(src, [(code, "error", *token.span()) for token in tokens for code in codes])
