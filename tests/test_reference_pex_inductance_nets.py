"""Check whole net-selection blocks from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


PAIR = "PEX INDUCTANCE DIFFERENTIAL PAIR"
VICTIM = "PEX INDUCTANCE VICTIM"
PATH = "PEX INDUCTANCE VICTIM PATH"
_FIELDS = re.compile(r'"[^"\r\n]*"|\S+')


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexInductanceNets(CrossParserChecks):
    def test_complete_listings(self):
        counts = {PAIR: (1, 2), VICTIM: (1,), PATH: (1,)}
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=counts))
        for title, sizes in counts.items():
            for index, (src, count) in enumerate(zip(pages[title], sizes, strict=True), 1):
                with self.subTest(title=title, block=index):
                    tree, _ = self.trees(src)
                    nodes = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == title.split()]
                    self.assertEqual(len(nodes), count)
                    if title == PAIR and index == 1:
                        self.check(src, "semantic.pex.inductance_source", nodes[0].arguments[0].source_text)
                    else:
                        self.check(src)
                    for node in nodes:
                        words = list(_FIELDS.finditer(src, node.start_offset, node.end_offset))
                        self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                        self.assertEqual([w[0].upper() for w in words[:len(node.keywords)]], node.keywords)
                        fields = words[len(node.keywords):]
                        for arg, word in zip(node.arguments, fields, strict=True):
                            self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                            if word[0].upper() in {"LAYOUTNAMES", "SOURCENAMES"}:
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (word[0].upper(), []))
                            elif word[0].startswith('"'):
                                self.assertIsInstance(arg, ast.StringLiteral)
                                self.assertEqual(arg.value, word[0][1:-1])
                            elif title == VICTIM and word is fields[-1]:
                                self.assertIsInstance(arg, ast.NumberLiteral)
                                self.assertEqual(arg.value, float(word[0]))
                            else:
                                self.assertIsInstance(arg, ast.TraceName)
                                self.assertEqual(arg.name, word[0])
