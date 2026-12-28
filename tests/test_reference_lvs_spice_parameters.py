"""Check complete SVRF listings from the optional local SPICE parameter topics."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


IGNORE = "LVS SPICE IGNORE PARAMETER"
RENAME = "LVS SPICE RENAME PARAMETER"
_ROW = re.compile(r"(?im)^[ \t]*(LVS SPICE (?:IGNORE|RENAME) PARAMETER)\b[^\r\n/]*")
_FIELD = re.compile(r'("\w+"|\w+)(?:\((\w+)\))?')


def _name(match, group):
    word = match[group]
    site = dict(start_offset=match.start(group), end_offset=match.end(group))
    if word.startswith('"'):
        return ast.StringLiteral(word[1:-1], **site)
    return ast.TraceName(word, **site)


def _expected(row):
    head = row[1].upper()
    fields = list(_FIELD.finditer(row.string, row.end(1), row.end()))
    args = []
    for i, field in enumerate(fields):
        if head == IGNORE or i < 2:
            args.append(_name(field, 1))
        elif field[1].upper() in {"C", "D", "J", "L", "M", "Q", "R", "V", "SUBCKT", "X"}:
            model = _name(field, 2) if field[2] else None
            args.append(ast.DeviceSelector(_name(field, 1), model,
                                           start_offset=field.start(), end_offset=field.end()))
        else:
            args.append(ast.GeometryOption(field[1].upper(), [],
                                           start_offset=field.start(), end_offset=field.end()))
    return ast.Directive(head.split(), args, start_offset=row.start(1), end_offset=fields[-1].end())


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceSpiceParameters(CrossParserChecks):
    def check_listing(self, src, *, conflict=False):
        tree, _ = self.trees(src)
        expected = [_expected(row) for row in _ROW.finditer(src)]
        self.assertTrue(expected)
        self.assertEqual(len(tree.statements), sum(bool(line.strip()) for line in src.splitlines()))
        for node, want in zip(tree.statements, expected):
            self.assertTrue(want.structurally_equal(node), "Incorrect SPICE parameter fields")
            self.assertEqual([(n.start_offset, n.end_offset) for n in node.walk()],
                             [(n.start_offset, n.end_offset) for n in want.walk()])
        if conflict:
            site = expected[1].arguments[0]
            self.check_diagnostics(src, [("semantic.lvs_spice.conflicting_rename", "error",
                                          site.start_offset, site.end_offset)])
        else:
            self.check(src)
        return len(expected)

    def test_marked_decks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        pages = dict(reference_pages(root, titles={IGNORE, RENAME}))
        for title, indices in ((IGNORE, (2, 4)), (RENAME, (2,))):
            blocks = pages[title]
            self.assertEqual(tuple(i for i, b in enumerate(blocks, 1) if _ROW.search(b)), indices)
            for i in indices:
                with self.subTest(topic=title, block=i):
                    self.assertEqual(self.check_listing(blocks[i-1]), 1)

    def test_rename_description_decks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={RENAME}, all_pre=True)
        # The usage discussion includes one deliberately overlapping pair.
        for index, count in ((2, 2), (5, 1), (7, 2), (10, 2), (12, 1), (13, 2),
                             (14, 2), (15, 4), (16, 1)):
            with self.subTest(block=index):
                self.assertEqual(self.check_listing(blocks[index-1], conflict=index == 14), count)
