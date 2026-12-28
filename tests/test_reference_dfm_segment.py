"""Check the marked segmentation examples only when the reference is available."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)"
_SEGMENT = re.compile(
    r"\bDFM\s+SEGMENT\s+(?P<layer>\(\s*\w+\s*\)|\w+)\s+(?P<first>" + _NUMBER + r")"
    r"(?:\s+(?P<gap>" + _NUMBER + r")(?:\s+(?P<option>DISTRIBUTE\s+(?P<mode>[023456])))?)?"
    r"(?=[ \t]*(?://|$))", re.M | re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class DfmSegmentReference(CrossParserChecks):
    def test_complete_blocks(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={"DFM SEGMENT"})
        self.assertEqual(len(blocks), 2)
        for index, (src, count) in enumerate(zip(blocks, (2, 1), strict=True), 1):
            with self.subTest(index=index):
                expected = list(_SEGMENT.finditer(src))
                self.assertEqual(len(expected), count)
                tree, _ = self.trees(src)
                ops = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DFM SEGMENT"]
                self.assertEqual(len(ops), count)
                for op, match in zip(ops, expected, strict=True):
                    self.assertEqual((op.start_offset, op.end_offset), match.span())
                    layer, *values = op.operands
                    self.assertEqual((layer.start_offset, layer.end_offset), match.span("layer"))
                    self.assertEqual(isinstance(layer, ast.ConstrainedExpr), match["layer"].startswith("("))
                    self.assertEqual(len(op.modifiers), int(bool(match["option"])))
                    if match["option"]:
                        option, = op.modifiers
                        self.assertEqual(option.kind, "DISTRIBUTE")
                        self.assertEqual((option.start_offset, option.end_offset), match.span("option"))
                        values.extend(option.arguments)
                    fields = [k for k in ("first", "gap", "mode") if match[k]]
                    self.assertEqual([(v.value, v.start_offset, v.end_offset) for v in values],
                                     [(float(match[k]), *match.span(k)) for k in fields])
                # Each example derives its edge input from one external layer.
                source, = re.findall(r"\bLENGTH\s+(\w+)", src, re.I)
                self.check(f"LAYER {source} 7\n" + src)
