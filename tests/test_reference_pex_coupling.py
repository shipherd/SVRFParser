"""Check complete SVRF listings in the optional external reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


COUPLING = "PEX 3DIC COUPLING"
REFERENCE = "PEX 3DREFERENCE"
DECKS = {COUPLING: (2, 4), REFERENCE: (1,)}
VALIDATE = DECKS


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexCoupling(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))

    def test_inventory(self):
        self.assertEqual({k: len(v) for k, v in self.pages.items()}, {COUPLING: 4, REFERENCE: 1})
        for title, indices in DECKS.items():
            blocks = self.pages[title]
            self.assertEqual(tuple(i for i, src in enumerate(blocks, 1) if re.search(r"(?im)^\s*PEX\b", src)),
                             indices)
            # The other coupling listings are replacement circuits, not rule decks.
            for i, src in enumerate(blocks, 1):
                if i not in indices:
                    self.assertTrue(src.lstrip().lower().startswith(".subckt"))

    def check_pair(self, option, key, value=None):
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual(option.kind, key[0].upper())
        self.assertEqual((option.start_offset, option.end_offset), (key.start(), (value or key).end()))
        if value is None:
            self.assertEqual(option.arguments, [])
            return
        number, = option.arguments
        self.assertIsInstance(number, ast.NumberLiteral)
        self.assertEqual((number.start_offset, number.end_offset), value.span())
        self.assertTrue(number.value == float(value[0]))

    def test_original_decks(self):
        for title, indices in DECKS.items():
            for index in indices:
                with self.subTest(topic=title, block=index):
                    src = self.pages[title][index - 1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    words = list(re.finditer(r"\S+", src))
                    if title == COUPLING:
                        model, request = tree.statements
                        self.assertEqual(model.keywords, ["PEX", "NETLIST", "3DIC"])
                        start = next(i for i, w in enumerate(words) if i and w[0].upper() == "PEX")
                        self.assertEqual((model.start_offset, model.end_offset), (words[0].start(), words[start-1].end()))
                        words = words[start:]
                        layer, mode, distance = request.arguments
                        self.assertIsInstance(layer, ast.TraceName)
                        self.assertTrue(layer.name == words[3][0] == model.arguments[0].name)
                        self.assertEqual((layer.start_offset, layer.end_offset), words[3].span())
                        digital = index == 4
                        self.assertEqual(len(words), 7 + digital)
                        self.assertEqual(mode.kind, "DIGITAL" if digital else "ANALOG")
                        self.check_pair(mode, words[4], words[5] if digital else None)
                        self.assertEqual(distance.kind, "MAXDISTANCE")
                        self.check_pair(distance, *words[-2:])
                    else:
                        request, = tree.statements
                        self.assertEqual(len(words), 6)
                        for opt, key, value in zip(request.arguments, words[2::2], words[3::2], strict=True):
                            self.check_pair(opt, key, value)
                    self.assertIsInstance(request, ast.Directive)
                    self.assertEqual(request.keywords, title.split())
                    self.assertEqual((request.start_offset, request.end_offset), (words[0].start(), words[-1].end()))
