import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class DfmEdgeRecoveryTests(CrossParserChecks):
    def assert_recovery(self, bad, gap, following, site):
        src = bad + gap + following
        self.check(src, "validation.parse_error", site)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            error, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
            self.assertEqual(offsets(kept), (len(bad + gap), len(src)))

    def test_dangling_qualifier_before_definition(self):
        for tail, sep in (("Trace", ":"), ("Wire Both::Inner", "::")):
            for following in ("Keep = COPY 7", "Keep { COPY 7 }"):
                with self.subTest(tail=tail, following=following):
                    self.assert_recovery("Bad = DFM OR EDGE " + tail + sep, "\n", following, sep)

    def test_wrapped_qualified_operand(self):
        tree, _ = self.trees("Out = DFM OR EDGE Trace::\nWire BOTH")
        op = tree.statements[0].expression
        self.assertEqual([layer.name for layer in op.operands], ["TRACE::WIRE"])
        self.assertEqual([flag.kind for flag in op.modifiers], ["BOTH"])

    def test_bad_selector_before_operation(self):
        for tail in ("BOTH", "Wire CONFLICTS BOTH"):
            for following in ("COPY 7", "DFM OR EDGE 7"):
                with self.subTest(tail=tail, following=following):
                    self.assert_recovery("Bad = DFM OR EDGE " + tail, " ", following, "BOTH")
