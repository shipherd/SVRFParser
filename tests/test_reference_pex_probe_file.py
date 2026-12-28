"""Check probe file statement fields against the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HEAD = "PEX PROBE FILE"
DECKS = {HEAD: (1, 3, 5, 8)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexProbeFile(CrossParserChecks):
    def test_statement_fields(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        blocks = pages[HEAD]
        self.assertEqual(len(blocks), 9)
        indices = tuple(i for i, src in enumerate(blocks, 1) if re.match(r"\s*PEX\s+PROBE\s+FILE\b", src, re.I))
        self.assertEqual(indices, DECKS[HEAD])
        for i in indices:
            with self.subTest(index=i):
                src = blocks[i - 1]
                row = re.fullmatch(r"\s*(PEX\s+PROBE\s+FILE\s+(\S+)(?:\s+(PROBEPORT))?)\s*", src, re.I)
                self.assertIsNotNone(row)
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), row.span(1))
                name, *options = node.arguments
                self.assertIsInstance(name, ast.TraceName)
                self.assertEqual((name.start_offset, name.end_offset), row.span(2))
                self.assertTrue(name.name == row[2])
                self.assertEqual(len(options), int(row[3] is not None))
                if options:
                    flag, = options
                    self.assertIsInstance(flag, ast.GeometryOption)
                    self.assertEqual((flag.kind, flag.arguments), (row[3].upper(), []))
                    self.assertEqual((flag.start_offset, flag.end_offset), row.span(3))
