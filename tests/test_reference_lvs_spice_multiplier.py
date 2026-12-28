"""Check complete SVRF multiplier declarations in the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, lvs_spice_multiplier
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "LVS SPICE MULTIPLIER NAME"
DECKS = {TITLE: (1, 3, 5, 7)}
VALIDATE = DECKS
_WORD = re.compile(r'"[^"\r\n]+"|\S+')


def _site(first, last=None):
    return dict(start_offset=first.start(), end_offset=(last or first).end())


def _position(src, offset):
    return src.count("\n", 0, offset)+1, offset-src.rfind("\n", 0, offset)


def _trace(words):
    start, _, component, source, layout, tolerance = words
    selector = ast.DeviceSelector(ast.TraceName(component[0], **_site(component)), **_site(component))
    args = [ast.TraceField(kind, ast.TraceName(word[0], **_site(word)), **_site(word))
            for kind, word in (("SOURCE", source), ("LAYOUT", layout))]
    value = ast.NumberLiteral(float(tolerance[0]), **_site(tolerance))
    args.append(ast.TraceField("TOLERANCE1", value, **_site(tolerance)))
    return ast.TraceProperty(component[0], args, selector, **_site(start, tolerance))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceLvsSpiceMultiplier(CrossParserChecks):
    def assert_statement(self, src, actual, expected):
        self.assertTrue(expected.structurally_equal(actual), "Incorrect statement fields")
        for node, want in zip(actual.walk(), expected.walk(), strict=True):
            start, end = want.start_offset, want.end_offset
            self.assertEqual((node.start_offset, node.end_offset), (start, end))
            self.assertEqual((node.line, node.col), _position(src, start))
            self.assertEqual((node.end_line, node.end_col), _position(src, end))
            self.assertTrue(node.source_text == src[start:end])

    def test_complete_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        blocks = dict(reference_pages(root, titles=DECKS))[TITLE]
        self.assertEqual(len(blocks), 8)
        # The intervening listings are SPICE instances, not SVRF statements.
        self.assertEqual(tuple(i for i, s in enumerate(blocks, 1) if s.lstrip().upper().startswith(TITLE)),
                         DECKS[TITLE])
        for index, count in zip(DECKS[TITLE], (1, 2, 1, 1), strict=True):
            with self.subTest(block=index):
                src = blocks[index-1]
                rows = [list(_WORD.finditer(src, *line.span())) for line in re.finditer(r"[^\r\n]+", src)]
                self.assertEqual(len(rows), 2 if index == 7 else 1)
                row = rows[0]
                self.assertEqual([w[0].upper() for w in row[:4]], TITLE.split())
                self.assertEqual(len(row), 4+count)
                names = []
                for token in row[4:]:
                    self.assertRegex(token[0], r'^"[^"]+"$')
                    names.append(ast.StringLiteral(token[0][1:-1], **_site(token)))
                expected = [ast.Directive(TITLE.split(), names, **_site(row[0], row[-1]))]
                if index == 7:
                    self.assertEqual([w[0].upper() for w in rows[1][:2]], ["TRACE", "PROPERTY"])
                    expected.append(_trace(rows[1]))
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), len(expected))
                for node, want in zip(tree.statements, expected, strict=True):
                    self.assert_statement(src, node, want)
                fields = list(lvs_spice_multiplier.fields(tree.statements[0]))
                self.assertEqual([role for role, _ in fields], ["literal"] * count)
                self.check_diagnostics(src, [])
