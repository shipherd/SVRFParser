"""Check actual RECON directives in the optional reference listings."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


ADD = "DRC RECON ADD CHECK"
REMOVE = "DRC RECON REMOVE CHECK"
ADD_LAYER = ADD + " BY LAYER"
REMOVE_LAYER = REMOVE + " BY LAYER"
SELECT = "DRC SELECT CHECK"
UNSELECT = "DRC UNSELECT CHECK"

# Ordered heads and operand counts, including continuations and adjacent controls.
_LISTINGS = {
    ADD: {1: ((ADD, 2),), 2: ((ADD, 1), (ADD, 1)), 4: ((ADD, 1),), 5: ((ADD, 1),), 7: ((ADD, 2),)},
    ADD_LAYER: {2: ((ADD_LAYER, 1),), 3: ((ADD_LAYER, 1), (ADD, 1)),
                4: ((ADD_LAYER, 1),), 5: ((UNSELECT, 1), (ADD_LAYER, 1))},
    REMOVE: {1: ((REMOVE, 1),), 2: ((ADD_LAYER, 1), (REMOVE, 5)), 4: ((REMOVE, 1),)},
    REMOVE_LAYER: {2: ((REMOVE_LAYER, 1),), 3: ((ADD, 2), (REMOVE_LAYER, 1))},
}
_ROW = re.compile(r"^[ \t]*(DRC[ \t]+(?:RECON[ \t]+(?:ADD|REMOVE)|(?:UN)?SELECT)"
                  r"[ \t]+CHECK(?:[ \t]+BY[ \t]+LAYER)?)\b", re.I | re.M)
_FIELD = re.compile(r"\S+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDrcRecon(CrossParserChecks):
    def test_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=_LISTINGS))
        self.assertEqual(pages.keys(), _LISTINGS.keys())
        for title, listings in _LISTINGS.items():
            blocks = pages[title]
            present = {i for i, src in enumerate(blocks, 1)
                       if any(" ".join(m[1].upper().split()) == title for m in _ROW.finditer(src))}
            self.assertEqual(present, listings.keys())
            for index, shape in listings.items():
                with self.subTest(topic=title, block=index):
                    src = blocks[index-1]
                    full = title == REMOVE_LAYER and index == 3
                    fields = self.check_rows(src, shape, 13 if full else len(shape))
                    layers = [args[0] for (head, _), args in zip(shape, fields, strict=True)
                              if head.endswith("BY LAYER")]
                    if layers and not full:
                        layer, = layers
                        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *layer.span())])
                        self.check("LAYER " + layer[0] + " 1\n" + src)
                    else:
                        self.check(src)

            # The borrowed SELECT block is context, not an additional RECON example.
            if title in (ADD, REMOVE):
                for index in ((4, 5) if title == ADD else (4,)):
                    with self.subTest(topic=title, context=3, block=index):
                        src = blocks[2] + "\n" + blocks[index-1]
                        selected, recon = self.check_rows(src, ((SELECT, 3), (title, 1)), 2)
                        name, = recon
                        self.assertEqual(name[0] in {f[0] for f in selected}, index == 4)
                        if index == 5:
                            self.check_diagnostics(src, [("semantic.drc_recon.not_selected", "error", *name.span())])
                        else:
                            self.check(src)

    def check_rows(self, src, shape, count):
        rows = list(_ROW.finditer(src))
        self.assertEqual([" ".join(row[1].upper().split()) for row in rows], [head for head, _ in shape])
        fields = []
        for row, (_, arity) in zip(rows, shape, strict=True):
            words = _FIELD.finditer(src, row.end(1))
            fields.append([next(words) for _ in range(arity)])
        _, roots = self.trees(src)
        for root in roots:
            self.assertEqual(len(root["statements"]), count)
            nodes = [n for n in root["statements"] if n["type"] == "Directive"]
            for node, row, (head, _), args in zip(nodes, rows, shape, fields, strict=True):
                self.assertEqual(node["keywords"], head.split())
                self.assertEqual(offsets(node), (row.start(1), args[-1].end()))
                for arg, word in zip(node["arguments"], args, strict=True):
                    self.assertEqual(offsets(arg), word.span())
                    if head.endswith("BY LAYER"):
                        self.assertEqual((arg["type"], arg["name"]), ("LayerRef", word[0].upper()))
                    else:
                        self.assertEqual((arg["type"], arg["value"]), ("StringLiteral", word[0]))
        return fields
