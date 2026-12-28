"""DFM RECTANGLES numeric calls, field ownership and recovery."""

import json
import os

from svrf_parser import ast, dfm_rectangles, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_START = "X = DFM RECTANGLES "


class DfmRectanglesContracts(CrossParserChecks):
    def test_max_calls_and_mode(self):
        for body, fields in (
            ('(max(1,2)) max(2,3) "h" 4 max (3,4) OFFSET max(1,2) "dy"',
             ["(max(1,2))", "max(2,3)", "4", "max (3,4)", "max(1,2)"]),
            ('(1 OR 2) MAX MINSIZE 0 max(1,2) REPEAT 1 NREPEATS max(2,3) TAG "t" FILTERY max(3,4)',
             ["(1 OR 2)", "0", "max(1,2)", "1", "max(2,3)", "max(3,4)"]),
        ):
            with self.subTest(body=body):
                src = _START + body + "\nMAX = COPY 1"
                tree, _ = self.trees(src)
                self.check(src)
                result, following = tree.statements
                op = result.expression
                self.assertEqual((op.source_text, following.name), ("DFM RECTANGLES " + body, "MAX"))
                self.assertEqual([(role, x.source_text) for role, x in dfm_rectangles.fact_fields(op)],
                                 [("layer", fields[0]), *(("scalar", x) for x in fields[1:])])

    def test_bad_fields_keep_following_statement(self):
        for tail, site, following in (
            ("[k = 2] MAX", "[", "Y = COPY 1"),
            ("1 2 [k = 3] 4", "[", "Y = COPY 1"),
            ("1 MAX REPEAT 1 TAG [k = 1]", "[", "Y = COPY 1"),
            ("1 MAX FILTERX 2 +", "2", "3 OR 4"),
            ("1 2 3 4 OFFSET 6 *", "6", "COPY 2"),
            ("1 MAX REPEAT 3 NREPEATS 4 /", "4", "Y = COPY 1"),
            ("1 MAX REPEAT 2 + NOWARN", "2", "Y = COPY 1"),
            ("1 2 3 4 OFFSET abs(2", "abs", "Y = COPY 1"),
            ('1 MAX REPEAT 2 TAG "K" + 3', "+", "Y = COPY 1"),
            ("1 MAX + 4", "+", "Y = COPY 1"),
            ('1 2 3 4 "K" * 5', "*", "Y = COPY 1"),
            ("1 MAX REPEAT 1 NREPEATS", "ALL", "ALL OR 2"),
            ("1", "MAX", "MAX OR 2"),
        ):
            with self.subTest(tail=tail):
                src = _START + tail + "\n" + following
                self.check(src, "validation.parse_error", site)
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual([e.code for e in errors], ["parser.parse_error"])
                bad, keep = tree.statements
                self.assertIsInstance(bad, ast.ErrorNode)
                self.assertEqual(keep.source_text, following)
                if os.getenv("SVRF_NATIVE_EXE"):
                    failed, good = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((failed["type"], good["type"], offsets(good)),
                                     ("ErrorNode", type(keep).__name__, (keep.start_offset, keep.end_offset)))

    def test_rectangle_value_contract(self):
        for body, code, site in (
            ("(DFM OR EDGE 1) MAX", "dfm_rectangles.layer_kind", "(DFM OR EDGE 1)"),
            ("1.5 MAX", "dfm_rectangles.layer_kind", "1.5"),
            ("1 2 3 (2-2)", "dfm_rectangles.dimension", "(2-2)"),
            ('1 "w" 2 3 OFFSET "dx" (-1)', "dfm_rectangles.offset", "(-1)"),
            ("1 MAX MINSIZE 0 (-2)", "dfm_rectangles.minsize", "(-2)"),
            ("1 MAX RESGRID 1 2.5", "dfm_rectangles.resgrid", "2.5"),
            ("1 MAX REPEAT 2 NREPEATS (1/0)", "numeric.domain", "(1/0)"),
            ("1 MAX FILTERX (1 OR 2)", "numeric.expression", "(1 OR 2)"),
        ):
            with self.subTest(body=body):
                src = _START + body
                self.trees(src)
                self.check(src, "semantic." + code, site)
