"""Same-line statement boundaries after the argument-free DISCONNECT."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


ENABLED = "DRC INCREMENTAL CONNECT YES\n"
NAR = "DRC TOLERANCE FACTOR NAR"


class DisconnectAdjacent(CrossParserChecks):
    def test_adjacent_directives_in_guard(self):
        for row in (NAR + " 0.25", "precision 80", 'TITLE "Run"', "SNAP OFFGRID YES"):
            with self.subTest(row=row):
                src = ENABLED + "#IFDEF F\nDisconnect /* gap */ " + row + "\n#ENDIF"
                tree, _ = self.trees(src)
                reset, setting = tree.statements[-1].then_body
                self.assertEqual((reset.source_text, reset.arguments), ("Disconnect", []))
                self.assertEqual(setting.source_text, row)
                self.check(src)

    def test_non_statements_remain_invalid_arguments(self):
        for tail in ("EXTRA", "DRC TOLERANCE", '"PRECISION"', "PRECISION::K", "K::PRECISION",
                     "$PRECISION", "PRECISION-X", "COPY A", "NET AREA A", "DRC EXECUTE LUP_GROW A"):
            with self.subTest(tail=tail):
                row = "DISCONNECT " + tail
                self.check(ENABLED + row, "semantic.directive.argument_shape", row)

    def test_bad_argument_stops_before_next_directive(self):
        bad = "DISCONNECT EXTRA"
        row = NAR + " 0.25"
        src = ENABLED + bad + " " + row
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements[1:]], [bad, row])
        self.check(src, "semantic.directive.argument_shape", bad)

    def test_recover_missing_tolerance(self):
        src = ENABLED + "DISCONNECT " + NAR + "\nLAYER K 41"
        tree, ds = parse_with_diagnostics(src)
        _, reset, error, layer = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((reset.source_text, error.source_text, layer.source_text), ("DISCONNECT", NAR, "LAYER K 41"))
        self.assertEqual([(d.code, src[d.start_offset:d.end_offset]) for d in ds], [("parser.parse_error", "LAYER")])
        self.check(src, "validation.parse_error", "LAYER")
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [(type(n).__name__, (n.start_offset, n.end_offset)) for n in tree.statements])
