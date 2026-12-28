"""Check device filters against the optional local reference listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexNetlistFilter(CrossParserChecks):
    def test_filter_listings(self):
        title = "PEX NETLIST FILTER"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles={title}))[title]
        self.assertEqual(len(blocks), 6)
        row = re.compile(r"\s*(PEX\s+NETLIST\s+FILTER)\s+((\w+)(?:\((\w+)\))?)\s+(\w+)\s*", re.I)
        # The remaining blocks are netlists rather than rule decks.
        for index, option, has_model in ((2, "SOURCE", True), (5, "SHORT", False)):
            with self.subTest(index=index):
                src = blocks[index-1]
                match = row.fullmatch(src)
                self.assertIsNotNone(match)
                self.assertEqual(match[4] is not None, has_model)
                self.assertEqual(match[5].upper(), option)
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (match.start(1), match.end(5)))
                selector, flag = node.arguments
                self.assertIsInstance(selector, ast.DeviceSelector)
                self.assertEqual((selector.start_offset, selector.end_offset), match.span(2))
                for group, name in ((3, selector.component_type), (4, selector.component_subtype)):
                    if match[group] is None:
                        self.assertIsNone(name)
                    else:
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertTrue(name.name == match[group])
                        self.assertEqual((name.start_offset, name.end_offset), match.span(group))
                self.assertIsInstance(flag, ast.GeometryOption)
                self.assertEqual((flag.kind, flag.arguments), (option, []))
                self.assertEqual((flag.start_offset, flag.end_offset), match.span(5))
