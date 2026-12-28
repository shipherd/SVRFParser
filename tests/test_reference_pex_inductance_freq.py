"""Check complete inductance settings against the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_BASE = "PEX INDUCTANCE"
_FREQ = _BASE + " FREQUENCY"
_TIME = _BASE + " SWITCH TIME"
_NET_FREQ = _BASE + " ... FREQUENCY"
_NET_TIME = _BASE + " ... SWITCH TIME"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexInductanceFreq(CrossParserChecks):
    def test_complete_listings(self):
        counts = {_FREQ: 2, _TIME: 1, _NET_FREQ: 2, _NET_TIME: 2}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=counts))
        for title, count in counts.items():
            self.assertEqual(len(pages[title]), count)
            for index, src in enumerate(pages[title], 1):
                with self.subTest(title=title, block=index):
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    words = list(re.finditer(r"\S+", src))
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    expected = (_TIME if title == _TIME else _BASE).split()
                    self.assertEqual(node.keywords, expected)
                    i = len(expected)
                    self.assertEqual([w[0].upper() for w in words[:i]], expected)
                    per_net = title in {_NET_FREQ, _NET_TIME}
                    if per_net:
                        selector, net = node.arguments[:2]
                        self.assertIsInstance(selector, ast.GeometryOption)
                        self.assertEqual((selector.kind, selector.arguments), (words[i][0].upper(), []))
                        self.assertEqual((selector.start_offset, selector.end_offset), words[i].span())
                        self.assertIsInstance(net, ast.TraceName)
                        self.assertEqual(net.name, words[i+1][0])
                        self.assertEqual((net.start_offset, net.end_offset), words[i+1].span())
                        self.check(src, "semantic.pex.inductance_source", words[i][0])
                        i += 2
                    else:
                        self.check(src)
                    options = node.arguments[2 if per_net else 0:-1]
                    kinds = []
                    if title in {_FREQ, _NET_FREQ}:
                        kinds = (["MAXIMUM"] if index == 2 else []) + ["FREQUENCY"]
                    elif title == _NET_TIME:
                        kinds = ["SWITCH TIME"]
                    for option, kind in zip(options, kinds, strict=True):
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.arguments), (kind, []))
                        end = i + len(kind.split())
                        self.assertEqual(kind, " ".join(w[0].upper() for w in words[i:end]))
                        self.assertEqual((option.start_offset, option.end_offset), (words[i].start(), words[end-1].end()))
                        i = end
                    self.assertEqual(i, len(words)-1)
                    value = node.arguments[-1]
                    self.assertIsInstance(value, ast.NumberLiteral)
                    self.assertEqual(value.value, float(words[i][0]))
                    self.assertEqual((value.start_offset, value.end_offset), words[i].span())
