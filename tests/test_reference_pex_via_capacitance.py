"""Check whole via-capacitance listings from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexViaCapacitance(CrossParserChecks):
    def test_complete_listings(self):
        title = "PEX VIA CAPACITANCE"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 5)
        for index, source in enumerate(blocks, 1):
            with self.subTest(block=index):
                tree, _ = self.trees(source)
                self.check(source)
                tokens = [m for m in re.finditer(r"//[^\r\n]*|\S+", source) if not m[0].startswith("//")]
                end = 5 if index == 5 else 4
                paired = index in (3, 4)
                self.assertEqual(len(tokens), end + (4 if paired else 0))
                self.assertEqual(len(tree.statements), 2 if paired else 1)
                via = tree.statements[0]
                self.assertIsInstance(via, ast.Directive)
                self.assertEqual(via.keywords, title.split())
                self.assertEqual(via.keywords, [t[0].upper() for t in tokens[:3]])
                self.assertEqual((via.start_offset, via.end_offset), (tokens[0].start(), tokens[end-1].end()))
                for field, token in zip(via.arguments, tokens[3:end], strict=True):
                    self.assertIsInstance(field, ast.GeometryOption)
                    self.assertEqual((field.kind, field.arguments), (token[0].upper(), []))
                    self.assertEqual(field.source_text, token[0])
                    self.assertEqual((field.start_offset, field.end_offset), token.span())
                self.assertIn(via.arguments[0].kind, {"YES", "NO"})
                if index == 5:
                    self.assertEqual(via.arguments[1].kind, "DIAGONAL")
                if paired:
                    contact = tree.statements[1]
                    self.assertIsInstance(contact, ast.Directive)
                    self.assertEqual(contact.keywords, [t[0].upper() for t in tokens[end:]])
                    self.assertEqual(contact.keywords[:3], ["PEX", "CONTACT", "CAPACITANCE"])
                    self.assertEqual(contact.arguments, [])
                    self.assertEqual((contact.start_offset, contact.end_offset),
                                     (tokens[end].start(), tokens[-1].end()))
