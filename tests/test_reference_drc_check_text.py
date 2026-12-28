"""Complete CHECK TEXT input listings in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


# None identifies a filename, not an option. ERC block 1 is incomplete; 3, 5 and 7 are output.
_SHAPES = {
    "DRC CHECK TEXT": {1: ("COMMENTS", "RFI"), 2: (None,)},
    "ERC CHECK TEXT": {2: ("COMMENTS", "RFI"), 4: ("ALL",), 6: ("NONE",)},
}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceCheckText(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_SHAPES))
        self.assertEqual(pages.keys(), _SHAPES.keys())
        for title, shapes in _SHAPES.items():
            blocks = pages[title]
            self.assertEqual(len(blocks), 2 if title.startswith("DRC") else 7)
            for index, expected in shapes.items():
                with self.subTest(topic=title, block=index):
                    src = blocks[index-1]
                    _, roots = self.trees(src)
                    self.check(src)
                    row, = re.finditer(r"(?im)^[ \t]*(" + title + r")([^\r\n]*)", src)
                    fields = list(re.finditer(r"\S+", row[2]))
                    self.assertEqual(len(fields), len(expected))
                    for root in roots:
                        node, = root["statements"]
                        self.assertEqual((node["type"], node["keywords"]), ("Directive", title.split()))
                        self.assertEqual(offsets(node), (row.start(1), row.start(2)+fields[-1].end()))
                        for arg, field, mode in zip(node["arguments"], fields, expected, strict=True):
                            self.assertEqual(offsets(arg), (row.start(2)+field.start(), row.start(2)+field.end()))
                            if mode is None:
                                self.assertEqual((arg["type"], arg["name"]), ("TraceName", field[0]))
                            else:
                                self.assertEqual(field[0].upper(), mode)
                                self.assertEqual((arg["type"], arg["kind"], arg["arguments"]),
                                                 ("GeometryOption", mode, []))
