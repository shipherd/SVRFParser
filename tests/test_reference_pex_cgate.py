"""Verify complete gate capacitance listings from the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX EXTRACT CGATE"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexCgate(CrossParserChecks):
    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        indices = [i for i, src in enumerate(blocks, 1) if re.search(r"(?i)\bPEX\s+EXTRACT\s+CGATE\b", src)]
        self.assertEqual(indices, [1, 2, 3, 4, 5, 6, 8])
        for index in indices:
            with self.subTest(index=index):
                src = blocks[index-1]
                tree, _ = self.trees(src)
                rows = list(re.finditer(r"(?m)^[^\S\r\n]*\S[^\r\n]*", src))
                self.assertEqual(len(rows), 2 if index in {2, 3, 5} else 1)
                for node, row in zip(tree.statements, rows, strict=True):
                    words = list(re.compile(r"\S+").finditer(src, row.start(), row.end()))
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, TITLE.split())
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    *selectors, coupling = node.arguments
                    self.assertTrue(selectors)
                    for field, token in zip(selectors, words[3:-2], strict=True):
                        self.assertEqual((field.start_offset, field.end_offset), token.span())
                        if token[0].upper() == "ALL":
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), ("ALL", []))
                        else:
                            self.assertIsInstance(field, ast.TraceName)
                            self.assertEqual(field.name, token[0])
                    self.assertIsInstance(coupling, ast.GeometryOption)
                    self.assertEqual(coupling.kind, "COUPLING")
                    self.assertEqual((coupling.start_offset, coupling.end_offset), (words[-2].start(), words[-1].end()))
                    mode, = coupling.arguments
                    self.assertIsInstance(mode, ast.GeometryOption)
                    self.assertEqual((mode.kind, mode.arguments), (words[-1][0].upper(), []))
                    self.assertEqual((mode.start_offset, mode.end_offset), words[-1].span())
                if index == 5:
                    duplicate = words[3]
                    self.check_diagnostics(src, [("semantic.pex.duplicate_cgate", "error", *duplicate.span())])
                else:
                    self.check(src)
