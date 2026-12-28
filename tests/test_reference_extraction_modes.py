"""Check complete extraction-mode listings without storing reference text."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, extraction_modes
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


HYPER = "DRC HYPER CONNECT"
NETLIST = "PERC NETLIST"
DECKS = {HYPER: (1,), NETLIST: (4,)}
VALIDATE = {HYPER: (1,)}
_WORD = re.compile(r"\S+")


def _lines(src):
    for line in re.finditer(r"[^\r\n]+", src):
        code = line[0].partition("//")[0].rstrip()
        if code:
            yield list(_WORD.finditer(src, line.start(), line.start()+len(code)))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceExtractionModesTests(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        self.assertEqual(len(pages[HYPER]), 1)
        self.assertEqual(len(pages[NETLIST]), 4)
        # The preceding TVF fragments end with a placeholder, not a complete deck.
        for fragment in pages[NETLIST][:3]:
            self.assertTrue(re.search(r"(?im)^\s*TVF\b", fragment))
            self.assertTrue(fragment.rstrip().endswith("\n..."))
        for title, indices in DECKS.items():
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    rows = list(_lines(src))
                    tree, _ = self.trees(src)
                    directive = tree.statements[0]
                    self.assertIsInstance(directive, ast.Directive)
                    self.assertEqual(directive.keywords, title.split())
                    count = len(title.split())
                    self.assertEqual([m[0].upper() for m in rows[0][:count]], title.split())
                    options = rows[0][count:]
                    expected = ["YES", "ALL"] if title == HYPER else ["LAYOUT", "ANNOTATED"]
                    self.assertEqual([m[0].upper() for m in options], expected)
                    for (role, arg), token in zip(extraction_modes.fields(directive), options, strict=True):
                        self.assertEqual(role, "literal")
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments), (token[0].upper(), []))
                        self.assertEqual((arg.start_offset, arg.end_offset), token.span())
                        self.assertEqual(arg.source_text, token[0])
                    self.assertEqual((directive.start_offset, directive.end_offset),
                                     (rows[0][0].start(), rows[0][-1].end()))
                    if index in VALIDATE.get(title, ()):
                        self.assertEqual((len(rows), len(tree.statements)), (1, 1))
                        self.check(src)
                    else:
                        self.check_netlist(src, rows, tree.statements)

    def check_netlist(self, src, rows, statements):
        self.assertEqual(len(rows), 20)
        # Two assignments followed by the initializer and four single-line commands.
        ranges = ((0, 0), (1, 1), (2, 6), (7, 15), (16, 16), (17, 17), (18, 18), (19, 19))
        for node, (first, last) in zip(statements, ranges, strict=True):
            self.assertEqual((node.start_offset, node.end_offset), (rows[first][0].start(), rows[last][-1].end()))
        for node in statements[1:3]:
            self.assertIsInstance(node, ast.LayerAssignment)
        self.assertEqual([" ".join(n.keywords) for n in statements[3:]],
                         ["LVS PROPERTY INITIALIZE", "LVS ANNOTATE DEVICES", "LVS FILTER",
                          "MASK SVDB DIRECTORY", "DFM DATABASE"])
        # The first assignment uses the same external layer twice.
        layer = rows[1][4]
        uses = list(re.compile(r"\b" + re.escape(layer[0]) + r"\b", re.I).finditer(
            src, layer.start(), rows[1][-1].end()))
        self.assertEqual(len(uses), 2)
        self.check_diagnostics(src, [("semantic.reference.undefined", "error", *m.span()) for m in uses])
        self.check(f"LAYER {layer[0]} 71\n" + src)
