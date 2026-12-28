"""Keep PEX NETLIST directives distinct from external net-model file data."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages

SELECT = "PEX NETLIST SELECT FILE"
POSITION = "PEX NETLIST POSITION FILE"
POSTPROCESS = "PEX NETLIST POSTPROCESS"
DECKS = {SELECT: (1,), POSITION: (1,), POSTPROCESS: (1,)}
VALIDATE = {SELECT: (1,)}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexNetlistFiles(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))

    def test_inventory(self):
        self.assertEqual({k: len(v) for k, v in self.pages.items()}, {SELECT: 10, POSITION: 1, POSTPROCESS: 1})
        for title, blocks in self.pages.items():
            actual = tuple(i for i, src in enumerate(blocks, 1)
                           if re.search(r"(?im)^[ \t]*PEX\s+NETLIST\b", src))
            self.assertEqual(actual, DECKS[title])

    def test_net_model_file_reference(self):
        for index in VALIDATE[SELECT]:
            src = self.pages[SELECT][index - 1]
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertEqual(node.keywords, SELECT.split())
            name, = node.arguments
            self.assertIsInstance(name, ast.TraceName)
            field = re.search(r"\S+(?=\s*$)", src)
            self.assertEqual((name.start_offset, name.end_offset), field.span())
            self.assertTrue(name.name == field[0])

    def test_position_statement(self):
        original = self.pages[POSITION][0]
        # Keep the reversed file/format request out of the positive case.
        self.check(original, "validation.parse_error", "DSPF")
        primary, _, position = original.splitlines(keepends=True)
        src = primary + "PEX NETLIST Example.net DSPF LAYOUTNAMES\n" + position
        row = re.search(r"(?im)^PEX NETLIST POSITION FILE[ \t]+(\S+)", src)
        tree, _ = self.trees(src)
        self.check(src)
        layout, request, node = tree.statements
        self.assertEqual(layout.keywords, ["LAYOUT", "PRIMARY"])
        self.assertEqual(request.keywords, ["PEX", "NETLIST"])
        self.assertEqual(node.keywords, POSITION.split())
        self.assertEqual((node.start_offset, node.end_offset), row.span())
        option, = node.arguments
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.arguments), (row[1].upper(), []))
        self.assertEqual((option.start_offset, option.end_offset), row.span(1))

    def test_postprocess_command_tokens(self):
        src = self.pages[POSTPROCESS][0]
        tree, _ = self.trees(src)
        # The companion DSPF request omits a required naming choice.
        self.check(src, "semantic.directive.argument_shape", "DSPF")
        request, node = tree.statements
        self.assertEqual(request.keywords, ["PEX", "NETLIST"])
        self.assertEqual(node.keywords, POSTPROCESS.split())
        bracket, = node.arguments
        self.assertIsInstance(bracket, ast.BracketExpr)
        self.assertEqual((bracket.start_offset, bracket.end_offset), (src.index("["), src.rindex("]") + 1))
        command, = bracket.items
        self.assertIsInstance(command, ast.OperationClause)
        self.assertTrue(command.text == command.source_text == bracket.source_text[1:-1].strip())
        self.assertIn("|", command.text)

        complete = src.replace("DSPF", "DSPF LAYOUTNAMES", 1)
        contextual, _ = self.trees(complete)
        self.check(complete)
        _, postprocess = contextual.statements
        self.assertTrue(node.structurally_equal(postprocess))
