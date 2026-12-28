"""Direct checks for the optional global density settings listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "DRC DENSITY"
DECKS = {HEAD: (1, 2, 3)}
VALIDATE = {HEAD: (1, 2, 3)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDrcDensityTests(CrossParserChecks):
    def test_settings_and_operands(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        blocks = pages[HEAD]
        self.assertEqual(len(blocks), 3)
        for index, (mode, has_prefix) in enumerate((("YES", False), ("NO", True), (None, True)), 1):
            with self.subTest(index=index):
                src = blocks[index - 1]
                pattern = r"DRC\s+DENSITY"
                if mode:
                    pattern += r"\s+(?P<switch>INTERSECTING\s+(?P<choice>YES|NO))"
                if has_prefix:
                    pattern += r'\s+(?P<file>FILE\s+PREFIX\s+(?P<path>"[^"]+"))'
                match = re.fullmatch(r"\s*(?P<statement>" + pattern + r")\s*", src, re.I)
                self.assertIsNotNone(match)
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), match.span("statement"))
                self.assertEqual(len(node.arguments), int(bool(mode)) + int(has_prefix))
                if mode:
                    option = node.arguments[0]
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, "INTERSECTING")
                    self.assertEqual((option.start_offset, option.end_offset), match.span("switch"))
                    choice, = option.arguments
                    self.assertIsInstance(choice, ast.GeometryOption)
                    self.assertEqual(match["choice"].upper(), mode)
                    self.assertEqual((choice.kind, choice.arguments), (mode, []))
                    self.assertEqual((choice.start_offset, choice.end_offset), match.span("choice"))
                if has_prefix:
                    option = node.arguments[-1]
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual(option.kind, "FILE PREFIX")
                    self.assertEqual((option.start_offset, option.end_offset), match.span("file"))
                    path, = option.arguments
                    self.assertIsInstance(path, ast.StringLiteral)
                    self.assertTrue(path.value == match["path"][1:-1])
                    self.assertTrue(path.source_text == match["path"])
                    self.assertEqual((path.start_offset, path.end_offset), match.span("path"))
