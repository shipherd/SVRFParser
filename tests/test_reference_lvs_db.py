"""Check complete LVS DB listings from the optional local SVRF reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_PLAIN = "LVS DB LAYER"
_CONNECTED = "LVS DB CONNECTIVITY LAYER"
# Each is example block 1. Values are statement index, layer count and deck size.
_LISTINGS = {
    _PLAIN: (0, 1, 2),
    _CONNECTED: (4, 2, 6),
    "PEX FRACTURE_2D": (1, 1, 3),
    "PEX IGNORE RESISTANCE MARKER": (1, 1, 3),
    "PEX REPLACE VIANAME": (0, 4, 3),
}
_WORD = re.compile(r"\w+")


def _rows(src):
    for line in re.finditer(r"(?m)^[ \t]*([^/\r\n]+)", src):
        fields = list(_WORD.finditer(src, *line.span(1)))
        if fields:
            yield fields


def _missing_inputs(title, rows):
    # Select the referenced operands by the grammar of the listings, not by
    # which names the implementations happen to diagnose.
    if title == _CONNECTED:
        connect, first, second, port = rows[:4]
        yield "semantic.connect.unknown_layer", connect[1]
        for assignment in (first, second):
            yield "semantic.reference.undefined", assignment[1]
            yield "semantic.reference.undefined", assignment[3]
        yield "semantic.reference.undefined", port[3]
    elif title in {_PLAIN, "PEX REPLACE VIANAME"}:
        for name in rows[0][3:]:
            yield "semantic.reference.undefined", name
        if title == "PEX REPLACE VIANAME":
            via, physical = rows[2][3:]
            yield "semantic.reference.undefined", via
            yield "semantic.reference.undefined", physical
            yield "semantic.pex.via_layer", via
            yield "semantic.pex.physical_layer", physical


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsDb(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles=_LISTINGS))

    def test_full_listings(self):
        for title, (index, count, size) in _LISTINGS.items():
            with self.subTest(topic=title, block=1):
                src = self.pages[title][0]
                rows = list(_rows(src))
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), size)
                self.assertEqual(len(rows), size)
                row = rows[index]
                head = (_CONNECTED if title == _CONNECTED else _PLAIN).split()
                self.assertEqual([w[0].upper() for w in row[:len(head)]], head)
                names = row[len(head):]
                self.assertEqual(len(names), count)
                node = tree.statements[index]
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head)
                self.assertEqual((node.start_offset, node.end_offset), (row[0].start(), names[-1].end()))
                for arg, name in zip(node.arguments, names, strict=True):
                    self.assertIsInstance(arg, ast.LayerRef)
                    self.assertEqual(arg.name, name[0].upper())
                    self.assertEqual((arg.start_offset, arg.end_offset), name.span())
                if title == _CONNECTED:
                    self.assertEqual([n.name for n in node.arguments],
                                     [tree.statements[i].name for i in (1, 2)])
                self.check_diagnostics(src, [(code, "error", *word.span())
                                             for code, word in _missing_inputs(title, rows)])

    def test_with_declared_inputs(self):
        for title, count in ((_PLAIN, 1), (_CONNECTED, 3), ("PEX REPLACE VIANAME", 6)):
            with self.subTest(topic=title, block=1):
                src = self.pages[title][0]
                rows = list(_rows(src))
                names = dict.fromkeys(word[0].upper() for _, word in _missing_inputs(title, rows))
                self.assertEqual(len(names), count)
                declarations = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names, 1))
                if title == "PEX REPLACE VIANAME":
                    via, physical = rows[2][3:]
                    declarations += ("LAYER RouteLo 7\nLAYER RouteHi 8\n"
                                     f"CONNECT RouteLo RouteHi BY {via[0]}\n"
                                     f"LVS DB CONNECTIVITY LAYER {physical[0]}\n")
                self.check(declarations + src)
