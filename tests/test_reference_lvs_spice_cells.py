"""Check intact LVS directive rows from the optional manual."""

import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from svrf_parser.svrf_spec.dictionary_source import _Usage, dictionary_leaves
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


CELL = "LVS SPICE EXCLUDE CELL"
MOS = "LVS MOS SWAPPABLE PROPERTIES"


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsSpiceCellsTests(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles={CELL, MOS}))

    def directive(self, title):
        # One listing includes a non-SVRF annotation; the other omits part of
        # a device program. Neither is a complete deck. Keep the row unchanged.
        block, = self.pages[title]
        row, = (line for line in block.splitlines() if line.lstrip().upper().startswith(title))
        self.check(row)
        tree, _ = self.trees(row)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, title.split())
        fields = list(re.finditer(r'"[^"]*"|\S+', row.partition("//")[0]))
        self.assertEqual((node.start_offset, node.end_offset), (fields[0].start(), fields[-1].end()))
        for field, token in zip(node.arguments, fields[len(node.keywords):], strict=True):
            self.assertEqual((field.start_offset, field.end_offset), token.span())
            self.assertTrue(field.source_text == token[0])
        return node.arguments

    def test_exclusion_row(self):
        side, name = self.directive(CELL)
        self.assertIsInstance(side, ast.GeometryOption)
        self.assertEqual((side.kind, side.arguments), ("SOURCE", []))
        self.assertIsInstance(name, ast.StringLiteral)
        self.assertTrue("*" in name.value and name.value == name.source_text[1:-1])

    def test_exclusion_usage_variants(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        toc = json.loads((root / "toc.json").read_text(encoding="utf-8-sig"))
        page, = (p for p in dictionary_leaves(toc) if p["title"].upper() == CELL)
        usage = _Usage()
        usage.feed((root / page["href"].replace("\\", "/")).read_text(encoding="utf-8"))
        line, = usage.lines
        self.assertEqual([role for role, _ in line if role != "syntax"], ["required", "optional"])
        syntax = " ".join(text for role, text in line if role == "syntax")
        suffix, choices = re.findall(r"\[([^][]+)\]", syntax.upper())[:2]
        sides = [choice.split() for choice in choices.split("|")]
        self.assertTrue(suffix.strip() == "S" and sides == [["LAYOUT"], ["SOURCE"], ["LAYOUT", "SOURCE"]])
        for command in (CELL, CELL + suffix.strip()):
            for options in ([], *sides):
                row = " ".join([command, *options, "TileA", '"TileB*"'])
                src = row + "\nSOURCE PRIMARY Top"
                self.check(src)
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertEqual((node.source_text, following.source_text), (row, "SOURCE PRIMARY Top"))
                self.assertEqual([arg.kind for arg in node.arguments[:-2]], options)
                self.assertEqual((node.arguments[-2].name, node.arguments[-1].value), ("TileA", "TileB*"))

    def test_swappable_row(self):
        source, drain = self.directive(MOS)
        for name in (source, drain):
            self.assertIsInstance(name, ast.TraceName)
            self.assertTrue(name.name == name.source_text)
