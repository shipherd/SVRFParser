"""Check the complete edge union examples when a reference is configured."""
import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


OP = "DFM OR EDGE"
_ROW = re.compile(r"\bDFM[ \t]+OR[ \t]+EDGE\b((?:[ \t]+\w+)+)", re.I)
_WORD = re.compile(r"\w+")


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmOrEdge(CrossParserChecks):
    def test_operations_and_spans(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={OP})
        for index, (src, count) in enumerate(zip(blocks, (2, 1), strict=True), 1):
            with self.subTest(index=index):
                rows = list(_ROW.finditer(src))
                self.assertEqual(len(rows), count)
                _, trees = self.trees(src)
                for tree in trees:
                    ops = [n for n in descendants(tree) if n.get("op") == OP]
                    for op, row in zip(ops, rows, strict=True):
                        self.assertEqual((op["type"], offsets(op), op["constraints"]), ("DRCOp", row.span(), []))
                        words = list(_WORD.finditer(src, *row.span(1)))
                        flags = []
                        if words[-1][0].upper() in {"BOTH", "CONFLICTS"}:
                            flag = words.pop()
                            flags.append(("GeometryOption", flag[0].upper(), [], flag.span()))
                        self.assertEqual([(f["type"], f["kind"], f["arguments"], offsets(f)) for f in op["modifiers"]],
                                         flags)
                        self.assertEqual([(a["type"], offsets(a)) for a in op["operands"]],
                                         [("LayerRef", w.span()) for w in words])
                        self.assertTrue(all(a["name"] == w[0].upper() for a, w in zip(op["operands"], words)))
                if index == 2:
                    self.check(src)
