"""Use the complete worked decks from the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


DECKS = {
    "LVS MAXIMUM SHORT RESULTS": (1, 2),
    "LVS SHOW SEED PROMOTIONS MAXIMUM": (1,),
    "LVS LAYOUT DISABLE HIGH SHORTS CELL LIST": (1,),
}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsShortControls(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        for title, indices in DECKS.items():
            row = re.compile(r"^[ \t]*(" + re.escape(title) + r")[ \t]+(\S+)", re.I | re.M)
            for index in indices:
                with self.subTest(topic=title, block=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    match, = row.finditer(src)
                    _, node = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, title.split())
                    self.assertEqual((node.start_offset, node.end_offset), (match.start(1), match.end(2)))
                    arg, = node.arguments
                    self.assertEqual((arg.start_offset, arg.end_offset), match.span(2))
                    field = match[2]
                    if field.upper() == "ALL":
                        expected = ast.GeometryOption("ALL", [])
                    elif title.endswith("CELL LIST"):
                        expected = ast.LayerRef(field)
                    else:
                        expected = ast.NumberLiteral(int(field))
                    self.assertTrue(arg.structurally_equal(expected))
