"""Check complete global ratio report settings in the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, drc_nar_rdb
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "DRC NAR RDB"
DECKS = {TITLE: (1, 2)}
VALIDATE = DECKS
_ROW = re.compile(
    r"\s*(?P<row>DRC\s+NAR\s+RDB\s+"
    r"(?:(?P<detail>DETAILED\s+(?P<flag>YES|NO))\s+)?"
    r'(?P<prefix>FILE\s+PREFIX\s+(?P<name>"[^"\r\n]+")))\s*', re.I)


def _position(src, offset):
    return src.count("\n", 0, offset)+1, offset-src.rfind("\n", 0, offset)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDrcNarRdb(CrossParserChecks):
    def site(self, node, kind, row, group):
        start, end = row.span(group)
        self.assertIsInstance(node, kind)
        self.assertEqual((node.start_offset, node.end_offset), (start, end))
        self.assertEqual((node.line, node.col), _position(row.string, start))
        self.assertEqual((node.end_line, node.end_col), _position(row.string, end))
        self.assertTrue(node.source_text == row[group])

    def test_complete_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        self.assertEqual(len(blocks), len(DECKS[TITLE]))
        for index, detail in zip(DECKS[TITLE], ("NO", None), strict=True):
            with self.subTest(block=index):
                src = blocks[index-1]
                row = _ROW.fullmatch(src)
                self.assertIsNotNone(row)
                self.assertEqual(row["flag"] and row["flag"].upper(), detail)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.site(node, ast.Directive, row, "row")
                self.assertEqual(node.keywords, TITLE.split())
                self.assertEqual(len(node.arguments), 2 if detail else 1)
                if detail:
                    option = node.arguments[0]
                    self.site(option, ast.GeometryOption, row, "detail")
                    self.assertEqual(option.kind, "DETAILED")
                    switch, = option.arguments
                    self.site(switch, ast.GeometryOption, row, "flag")
                    self.assertEqual((switch.kind, switch.arguments), (detail, []))
                prefix = node.arguments[-1]
                self.site(prefix, ast.GeometryOption, row, "prefix")
                self.assertEqual(prefix.kind, "FILE PREFIX")
                name, = prefix.arguments
                self.site(name, ast.StringLiteral, row, "name")
                self.assertTrue(name.value == row["name"][1:-1])
                self.assertEqual(list(drc_nar_rdb.fields(node)),
                                 [("literal", arg.arguments[0]) for arg in node.arguments])
                self.check_diagnostics(src, [])
