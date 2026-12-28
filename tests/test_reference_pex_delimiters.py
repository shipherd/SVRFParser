"""Separate delimiter input statements from example netlist output."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


NET = "PEX NETLIST SMASHED_NET DELIMITER"
DEVICES = {"PEX NETLIST REPLICATED_DEVICE DELIMITER": 3, "PEX NETLIST SMASHED_DEVICE DELIMITER": 1}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexDelimiters(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={NET, *DEVICES}))

    def test_input_inventory(self):
        self.assertEqual({title: len(rows) for title, rows in self.pages.items()},
                         {NET: 3, "PEX NETLIST REPLICATED_DEVICE DELIMITER": 4,
                          "PEX NETLIST SMASHED_DEVICE DELIMITER": 2})
        for title, index in {NET: 2, **DEVICES}.items():
            inputs = [i for i, src in enumerate(self.pages[title], 1) if re.search(r"(?i)\bPEX\b", src)]
            self.assertEqual(inputs, [index])

    def check_statement(self, title, src):
        match = re.fullmatch(re.escape(title) + r"\s+('([^']+)')", src, re.IGNORECASE)
        self.assertIsNotNone(match)
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        self.assertEqual((node.start_offset, node.end_offset), match.span())
        arg, = node.arguments
        self.assertIsInstance(arg, ast.StringLiteral)
        self.assertTrue(arg.value == match[2], "Delimiter value changed")
        self.assertEqual((arg.start_offset, arg.end_offset), match.span(1))

    def test_original_net_statement(self):
        self.check_statement(NET, self.pages[NET][1])

    def test_device_statements_with_typographic_quotes_normalized(self):
        # These adaptations are not original strict-parse decks.
        for title, index in DEVICES.items():
            with self.subTest(topic=title, block=index):
                src = self.pages[title][index-1]
                self.assertEqual((src.count("\u2018"), src.count("\u2019")), (1, 1))
                self.check_statement(title, src.replace("\u2018", "'").replace("\u2019", "'"))
