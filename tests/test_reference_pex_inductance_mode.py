"""Check unmodified worked decks that contain the typed mode command."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


MODE = "PEX INDUCTANCE MODE"
DECKS = {MODE: (1, 3, 6, 9, 10, 13, 16)}
VALIDATE = {MODE: (1, 3, 6, 9, 10, 16)}
_MODE_ROW = re.compile(r"(?im)^[ \t]*(PEX[ \t]+INDUCTANCE[ \t]+MODE\b[^\r\n]*)")
_FIELD = re.compile(r'//[^\r\n]*|"([^"]*)"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexInductanceMode(CrossParserChecks):
    def test_worked_decks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=set(DECKS)))
        blocks = {i: src for i, src in enumerate(pages[MODE], 1) if _MODE_ROW.search(src)}
        self.assertEqual(tuple(blocks), DECKS[MODE])
        for index, src in blocks.items():
            with self.subTest(title=MODE, index=index):
                tree, _ = self.trees(src)
                rows = _MODE_ROW.finditer(src)
                nodes = (n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == MODE.split())
                for row, node in zip(rows, nodes, strict=True):
                    fields = [m for m in _FIELD.finditer(src, *row.span(1)) if not m[0].startswith("//")]
                    self.assertEqual((node.start_offset, node.end_offset), (fields[0].start(), fields[-1].end()))
                    self.assertIsNone(node.property_block)
                    for field, raw in zip(node.arguments, fields[3:], strict=True):
                        self.assertEqual((field.start_offset, field.end_offset), raw.span())
                        if raw[1] is not None:
                            self.assertIsInstance(field, ast.StringLiteral)
                            self.assertTrue(field.value == raw[1])
                        else:
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), (raw[0].upper(), []))
                if index in VALIDATE[MODE]:
                    self.check(src)
                else:
                    self.assertEqual(index, 13)
                    supply = tree.statements[-1]
                    self.assertEqual(supply.keywords, ["PEX", "GROUND"])
                    option = supply.arguments[0]
                    self.assertEqual(option.kind, "SOURCE")
                    self.check(src, "semantic.pex.supply_source", option.source_text)
                    self.check(src + '\nSOURCE PATH "InputNetlist"\nSOURCE PRIMARY Chip')
