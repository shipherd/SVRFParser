"""Check source locations and side ordering against the optional manual."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, chapter_blocks, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceRectangleEnclosure(CrossParserChecks):
    def test_marked_rule_and_edge_directed_comparison(self):
        title = "RECTANGLE ENCLOSURE"
        self.assertEqual(DECKS[title], (1, 2))
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, (whole, comparison)), = reference_pages(root, titles={title})
        tree, _ = self.trees(whole)
        first, check, second, final = tree.statements[0].body
        op = first.expression
        self.assertEqual((op.op, check.op, second.expression.op, final.op), (title, "ENC", "ENC", "INT"))
        abut, singular, outside, rule = op.modifiers
        self.assertEqual((abut.kind, singular.kind, outside.kind, rule.kind),
                         ("ABUT", "SINGULAR", "OUTSIDE ALSO", "GOOD"))
        line = re.search(r"\bGOOD[^\r\n]*", whole)
        self.assertEqual((rule.start_offset, rule.end_offset), (line.start(), line.start() + len(line[0].rstrip())))
        pairs = list(re.finditer(r"([\d.]+)\s+(OPPOSITE)", line[0]))
        self.assertEqual(len(pairs), 4)
        for side, pair in zip(rule.arguments, pairs, strict=True):
            self.assertEqual((side.start_offset, side.end_offset),
                             (line.start() + pair.start(), line.start() + pair.end()))
            self.assertEqual((side.spacing.value, side.metric.kind), (float(pair[1]), pair[2]))
        other, _ = self.trees(comparison)
        enc, = other.statements
        self.assertIsInstance(enc.operands[0], ast.EdgeDirectedLayer)
        self.assertTrue(enc.structurally_equal(second.expression))
        self.check("LAYER contact 1\nLAYER metal1 2\n" + whole)
        self.check("LAYER X 1\nLAYER metal1 2\nR { " + comparison + " }")

    def test_unmarked_rule_sequences(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        examples = chapter_blocks(root, "Rectangle Enclosure")
        # Four unmarked listings precede the two marked blocks. The second
        # uses typographic en spaces in place of ASCII field separators.
        self.assertEqual(len(examples), 6)
        for index, count in enumerate((4, 2, 4, 8)):
            with self.subTest(index=index):
                src = examples[index].replace("\u2002", " ")
                tree, _ = self.trees(src)
                op, = tree.statements
                bounds = op.modifiers[0].arguments
                self.assertEqual([(c.op, c.value.value) for c in bounds], [(">", 0), ("<", 90)])
                fields = [m for m in op.modifiers if m.kind in {"GOOD", "BAD"}]
                rows = [s.split() for s in src.splitlines() if s.strip().startswith(("GOOD", "BAD"))]
                self.assertEqual(len(fields), count)
                for field, row in zip(fields, rows, strict=True):
                    self.assertEqual(field.kind, row[0])
                    self.assertEqual([x.spacing.value for x in field.arguments], list(map(float, row[1:])))
                    self.assertTrue(all(x.metric is None for x in field.arguments))
                self.check("LAYER contact 1\nLAYER metal 2\nR { " + src + "\n}")
