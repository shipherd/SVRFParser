"""Check the unmodified bulk directives when the local reference is available."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "PEX EXTRACT BULK ... IDEAL"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexExtractBulk(CrossParserChecks):
    def test_bulk_directives(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={TITLE}))[TITLE]
        selected = [i for i, src in enumerate(blocks, 1) if re.search(r"(?i)\bPEX\s+EXTRACT\s+BULK\b", src)]
        self.assertEqual(selected, [2, 4])
        for index in selected:
            with self.subTest(index=index):
                src = blocks[index - 1]
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, TITLE.split()[:3])
                fields = list(re.finditer(r"\S+", src))
                self.assertEqual((node.start_offset, node.end_offset), (fields[0].start(), fields[-1].end()))
                self.assertEqual(node.arguments[-1].kind, "IDEAL")
                missing = []
                for arg, token in zip(node.arguments, fields[3:], strict=True):
                    self.assertEqual((arg.start_offset, arg.end_offset), token.span())
                    if token[0].startswith(":"):
                        self.assertEqual(arg.kind, ":")
                        pin, = arg.arguments
                        self.assertIsInstance(pin, ast.TraceName)
                        self.assertEqual((pin.start_offset, pin.end_offset), (token.start() + 1, token.end()))
                        self.assertEqual(pin.name, token[0][1:])
                    elif token[0].upper() != "IDEAL":
                        self.assertIsInstance(arg, ast.LayerRef)
                        self.assertEqual(arg.name, token[0].upper())
                        missing.append(("semantic.reference.undefined", "error", *token.span()))
                self.assertTrue(missing)
                self.check_diagnostics(src, missing)
