"""Verify whole external unit listings, including their equivalent scales."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, unit_scales
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {
    "UNIT CAPACITANCE": (1, 2),
    "UNIT LENGTH": (1, 2),
    "UNIT INDUCTANCE": (1,),
    "UNIT RESISTANCE": (1, 2),
}
VALIDATE = DECKS
_BASE = {"UNIT CAPACITANCE": "F", "UNIT INDUCTANCE": "H", "UNIT RESISTANCE": "OHM"}
_PREFIX = {"A": 1e-18, "F": 1e-15, "P": 1e-12, "N": 1e-9, "U": 1e-6, "M": 1e-3,
           "": 1, "K": 1e3, "MEG": 1e6, "G": 1e9, "T": 1e12}
_METRES = {"U": 1e-6, "MIL": 25.4e-6, "MM": 1e-3, "CM": 1e-2, "INCH": 25.4e-3, "M": 1}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceUnitScales(CrossParserChecks):
    def assert_span(self, node, src, start, end):
        def position(i):
            return src.count("\n", 0, i) + 1, i - src.rfind("\n", 0, i)

        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual((node.line, node.col), position(start))
        self.assertEqual((node.end_line, node.end_col), position(end))
        self.assertEqual(node.source_text, src[start:end])

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(range(1, len(blocks)+1)), indices)
            scales = []
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index-1]
                    tree, _ = self.trees(src)
                    self.check_diagnostics(src, [])
                    rows = list(re.finditer(r"[^\r\n]+", src))
                    self.assertEqual(len(rows), 2 if title == "UNIT INDUCTANCE" else 1)
                    for row, node in zip(rows, tree.statements, strict=True):
                        first, second, field = re.compile(r"\S+").finditer(src, *row.span())
                        self.assertEqual([first[0].upper(), second[0].upper()], title.split())
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual(node.keywords, title.split())
                        self.assertIsNone(node.property_block)
                        self.assert_span(node, src, first.start(), field.end())
                        arg, = node.arguments
                        self.assert_span(arg, src, *field.span())
                        if not scales:
                            symbol = field[0].upper()
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (symbol, []))
                            self.assertEqual(list(unit_scales.fields(node)), [("literal", arg)])
                            if title == "UNIT LENGTH":
                                scales.append(_METRES[symbol])
                            else:
                                self.assertTrue(symbol.endswith(_BASE[title]))
                                scales.append(_PREFIX[symbol.removesuffix(_BASE[title])])
                        else:
                            self.assertIsInstance(arg, ast.NumberLiteral)
                            self.assertEqual(list(unit_scales.fields(node)), [("scalar", arg)])
                            self.assertEqual(arg.value, float(field[0]))
                            scales.append(arg.value)
            self.assertEqual(len(scales), 2)
            self.assertEqual(scales[0], scales[1])
