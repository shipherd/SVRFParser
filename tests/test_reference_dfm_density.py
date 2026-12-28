"""Source locations in the complete DFM DENSITY reference examples."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets
from tests.reference_worked import reference_pages


OP = "DFM DENSITY"
_OPTION = re.compile(r"\b(WINDOW|CENTERS)\s+(\d+(?:\.\d+)?)|\b(GRADIENT|HALODEN\s+SAME)\b", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmDensity(CrossParserChecks):
    def test_complete_examples(self):
        (_, blocks), = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={OP})
        expected = [(2, 1, ["WINDOW", "CENTERS"]), (1, 0, ["WINDOW", "GRADIENT", "HALODEN SAME"])]
        for index, (src, (layers, bounds, kinds)) in enumerate(zip(blocks, expected, strict=True), 1):
            with self.subTest(index=index):
                head = re.search(r"\bDFM\s+DENSITY\b", src, re.I)
                stop = re.compile(r"^\s*\w+\s*=", re.M).search(src, head.end())
                end = len(src[:stop.start()].rstrip())
                options = list(_OPTION.finditer(src, head.end(), end))
                constraint = re.compile(r"([<>]=?|==|!=)\s*([\d.]+)").search(src, head.end(), options[0].start())
                inputs_end = constraint.start() if constraint else options[0].start()
                inputs = list(re.compile(r"\w+").finditer(src, head.end(), inputs_end))
                self.assertEqual((len(inputs), int(bool(constraint)), len(options)), (layers, bounds, len(kinds)))
                _, trees = self.trees(src)
                for tree in trees:
                    op, = [n for n in descendants(tree) if n.get("op") == OP]
                    self.assertEqual((op["type"], offsets(op)), ("DRCOp", (head.start(), end)))
                    self.assertEqual([(v["type"], offsets(v)) for v in op["operands"]],
                                     [("LayerRef", m.span()) for m in inputs])
                    self.assertEqual([offsets(c) for c in op["constraints"]], [constraint.span()] if constraint else [])
                    self.assertEqual([v["kind"] for v in op["modifiers"]], kinds)
                    for node, match in zip(op["modifiers"], options, strict=True):
                        self.assertEqual(offsets(node), match.span())
                        key = "values" if node["kind"] == "WINDOW" else "arguments"
                        self.assertEqual([offsets(v) for v in node[key]], [match.span(2)] if match[2] else [])
