"""Check just the embedded SVRF operation, not its host script."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


OP = "DFM CREATE LAYER POLYGONS"
_BODY = re.compile(r"\bDFM\s+CREATE\s+LAYER\s+POLYGONS\b\s*(\[([^\[\]]+)\])", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class DfmPolygonsReference(CrossParserChecks):
    def test_embedded_records(self):
        (_, blocks), = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={OP})
        host, = blocks
        match, = _BODY.finditer(host)
        src = "Result = " + match[0]
        body = _BODY.search(src)
        words = list(re.finditer(r"\S+", body[2]))
        _, trees = self.trees(src)
        for tree in trees:
            op = tree["statements"][0]["expression"]
            self.assertEqual((op["op"], offsets(op)), (OP, body.span()))
            block, = op["modifiers"]
            self.assertEqual((block["type"], offsets(block)), ("BracketExpr", body.span(1)))
            self.assertEqual(len(block["items"]), 3)
            i = 0
            for row in block["items"]:
                end = i + 1 + 2 * int(words[i][0])
                spans = [(body.start(2) + w.start(), body.start(2) + w.end()) for w in words[i:end]]
                self.assertEqual(offsets(row), (spans[0][0], spans[-1][1]))
                self.assertEqual([offsets(x) for x in row["arguments"]], spans)
                self.assertTrue(all(x["type"] == "NumberLiteral" and x["value"] == float(w[0])
                                    for x, w in zip(row["arguments"], words[i:end], strict=True)))
                i = end
            self.assertEqual(i, len(words))
