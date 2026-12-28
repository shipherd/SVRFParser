"""Verify the optional DRC PRINT measurement listings at their source offsets."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


AREA = "DRC PRINT AREA"
EXTENT = "DRC PRINT EXTENT"
PERIMETER = "DRC PRINT PERIMETER"
DECKS = {AREA: (1, 2), EXTENT: (1,), PERIMETER: (1,)}
VALIDATE = {AREA: (2,)}
_ARITIES = {AREA: (3, 2), EXTENT: (1,), PERIMETER: (3,)}
_ROW = re.compile(r"^[ \t]*(DRC[ \t]+PRINT[ \t]+(?:AREA|EXTENT|PERIMETER))\b([^\r\n/]*)", re.I | re.M)
_WORD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDrcPrintTests(CrossParserChecks):
    def test_layer_lists(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(pages.keys(), DECKS.keys())
        for title, indices in DECKS.items():
            blocks = pages[title]
            self.assertEqual(tuple(range(1, len(blocks)+1)), indices)
            for index, arity in zip(indices, _ARITIES[title], strict=True):
                with self.subTest(topic=title, index=index):
                    src = blocks[index-1]
                    row, = _ROW.finditer(src)
                    self.assertEqual(" ".join(row[1].upper().split()), title)
                    words = list(_WORD.finditer(src, *row.span(2)))
                    self.assertEqual(len(words), arity)
                    complete = index in VALIDATE.get(title, ())
                    _, roots = self.trees(src)
                    for root in roots:
                        nodes = root["statements"]
                        expected = (["LayerDef", "LayerAssignment", "Directive", "RuleCheckBlock", "RuleCheckBlock"]
                                    if complete else ["Directive"])
                        self.assertEqual([n["type"] for n in nodes], expected)
                        node = nodes[2 if complete else 0]
                        self.assertEqual(node["keywords"], title.split())
                        self.assertEqual(offsets(node), (row.start(1), words[-1].end()))
                        for arg, word in zip(node["arguments"], words, strict=True):
                            self.assertEqual(arg["type"], "LayerRef")
                            self.assertTrue(arg["name"] == word[0].upper())
                            self.assertEqual(offsets(arg), word.span())
                    if complete:
                        self.check(src)
                    else:
                        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *w.span())
                                                     for w in words])
                        declarations = "".join(f"LAYER {w[0]} {i}\n" for i, w in enumerate(words, 1))
                        self.check(declarations + src)
