"""Longest-match DFM heads must respect qualified names and new definitions."""

import json
import os

from svrf_parser import parse_with_diagnostics
from svrf_parser.operation_handlers import NAMED_OPERATION_PARSERS
from svrf_parser.operation_schema import OPERATION_SCHEMAS
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class DfmHeadBoundaries(CrossParserChecks):
    def test_registered_heads(self):
        strategies = {s.parse_strategy for s in OPERATION_SCHEMAS}
        self.assertFalse(NAMED_OPERATION_PARSERS.keys() - strategies)
        self.assertTrue(all(callable(f) for f in NAMED_OPERATION_PARSERS.values()))

    def test_qualified_edge_is_not_a_head(self):
        for body in ("DFM OR\nEDGE::Foo", "DFM\nOR EDGE::Foo"):
            with self.subTest(body=body):
                tree, _ = self.trees("X=" + body)
                expr = tree.statements[0].expression
                self.assertEqual((expr.op, expr.operands[0].name), ("DFM OR", "EDGE::FOO"))
        for body in ("DFM\nOR\nEDGE Foo Bar", "DFM OR EDGE\nFoo Bar"):
            with self.subTest(body=body):
                tree, _ = self.trees("X=" + body)
                self.assertEqual(tree.statements[0].expression.op, "DFM OR EDGE")

    def test_head_cannot_claim_next_definition(self):
        for prefix, following in (("DFM PATTERN", "FILTER = 2"), ("DFM CIRCLE", "GENERATE = 1"),
                                  ("DFM CIRCLE", "ANALYZE { COPY Foo }"),
                                  ("DFM CREATE LAYER", "POLYGONS = 2"),
                                  ("DFM", "STRIPE = 1"), ("DFM", "CLASSIFY = 1")):
            with self.subTest(prefix=prefix, following=following):
                tree, _ = self.trees("X=" + prefix + "\n" + following)
                first, second = tree.statements
                self.assertEqual(first.source_text, "X=" + prefix)
                self.assertEqual(second.source_text, following)

    def test_recovery_preserves_edge_definition(self):
        for following in ("EDGE=1", "EDGE {COPY Foo}"):
            with self.subTest(following=following):
                src = "X=DFM OR\n" + following
                tree, errors = parse_with_diagnostics(src)
                self.assertEqual(len(errors), 1)
                self.assertEqual(tree.statements[-1].source_text, following)
                if os.getenv("SVRF_NATIVE_EXE"):
                    native = json.loads(self.native(src, "--ast"))
                    self.assertEqual(len(native["statements"]), 2)
                    self.assertEqual(native["statements"][-1], tree.statements[-1].to_dict(False))

    def test_incomplete_control_preserves_definition(self):
        for prefix, word in (("DFM", "ASSERT"), ("DFM YS", "AUTOSTART"), ("DFM LEFDEF WARNING", "LIMIT")):
            for gap in (" ", "\n"):
                for tail in (" = COPY 1", "::Name = COPY 1", " { COPY 1 }"):
                    with self.subTest(prefix=prefix, gap=gap, tail=tail):
                        self.assert_control_recovery(prefix, gap, word + tail, word)
            for sep in (":", "::"):
                with self.subTest(prefix=prefix, sep=sep):
                    self.assert_control_recovery(prefix + " " + word + " " + sep, "\n", "Keep = COPY 7", sep)

    def assert_control_recovery(self, bad, gap, following, site):
        src = bad + gap + following
        self.check(src, "validation.parse_error", site)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual(len(diagnostics), 1)
        error, kept = tree.statements
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            error, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
            self.assertEqual(offsets(kept), (len(bad + gap), len(src)))
            self.assertEqual(kept["name"], tree.statements[-1].name)
