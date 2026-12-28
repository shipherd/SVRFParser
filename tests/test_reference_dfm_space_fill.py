"""Verify the optional reference's spacing checks and compressed fill examples."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, VALIDATE, chapter_blocks, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceSpaceFill(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(cls.root, titles={"DFM SPACE", "DFM FILL"}))

    def test_distance_and_edge_selection(self):
        self.assertEqual(DECKS["DFM SPACE"], (1, 2))
        plain, directed = self.pages["DFM SPACE"]
        for src, method in ((plain, "BY INT"), (directed, "BY EXT")):
            tree, _ = self.trees(src)
            op, = [x for x in tree.walk() if isinstance(x, ast.DRCOp) and x.op == "DFM SPACE"]
            self.assertEqual((op.modifiers[0].kind, op.modifiers[0].source_text), (method, method))
            layer, = op.operands
            if src == directed:
                self.assertIsInstance(layer, ast.EdgeDirectedLayer)
                self.assertEqual((layer.start_offset, layer.end_offset), (src.index("["), src.index("]") + 1))
                self.assertEqual(layer.mode, "positive")
            else:
                self.assertEqual(op.constraints[0].value.name, tree.statements[0].name)
                self.assertEqual(op.modifiers[1].kind, "HORIZONTAL")
            self.check("LAYER gate 1\nLAYER layer1 2\n" + src)
        # The filter rule is not marked. The listing after it is transcript output.
        filter_rule, _, *marked = chapter_blocks(self.root, "DFM Space")
        self.assertEqual(marked, [plain, directed])
        tree, _ = self.trees(filter_rule)
        op, = tree.statements[0].body
        self.assertEqual([x.kind for x in op.modifiers], ["BY INT", "HORIZONTAL", "REGION", "RECTANGLE_FILTER"])
        self.check("LAYER layer1 2\n" + filter_rule)

    def test_fill_outputs_and_keyword_locations(self):
        examples = self.pages["DFM FILL"]
        self.assertEqual(DECKS["DFM FILL"], tuple(range(1, 11)))
        self.assertEqual(VALIDATE["DFM FILL"], (1, 10))
        for i, count in enumerate((2, 0, 4, 2, 6, 0, 0, 0, 2, 2)):
            with self.subTest(block=i+1):
                src = examples[i]
                tree, _ = self.trees(src)
                ops = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DFM FILL"]
                self.assertEqual(len(ops), count)
                lines = list(re.finditer(r"\bDFM FILL [^\r\n]*", src))
                for op, match in zip(ops, lines, strict=True):
                    self.assertEqual((op.start_offset, op.end_offset), (match.start(), match.start()+len(match[0].rstrip())))
                    fields = list(re.finditer(r"\b(?:COLOR|HLAYER|COMPRESS|TEXTTAG|BLOCKOUT)\b", match[0]))
                    self.assertEqual([(x.kind, x.start_offset) for x in op.modifiers],
                                     [(x[0], match.start()+x.start()) for x in fields])
                    names = match[0][:fields[0].start() if fields else None].split()[2:]
                    self.assertEqual([x.source_text for x in op.operands], names)
                if i+1 in VALIDATE["DFM FILL"]:
                    self.check(src)

    def test_fill_with_surrounding_declarations_and_writers(self):
        examples = self.pages["DFM FILL"]
        self.check(examples[0] + "\n" + examples[1])
        for i, name in ((2, "M1_M2_M3_FILL"), (3, "Xspec"), (4, "FillSpec")):
            src = "LAYER A 1\nDFM SPEC FILL " + name + " INSIDE OF LAYER A\n" + examples[i]
            self.check(src)
            if i == 4:
                for writer in examples[5:8]:
                    self.check(src + "\n" + writer)
        self.check("LAYER layer0 2\nLAYER layer2 3\nLAYER layer3 4\n" + examples[8])
