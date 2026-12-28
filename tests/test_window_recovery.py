"""Window field boundaries next to signed coordinate directives."""
import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


class WindowRecoveryTests(CrossParserChecks):
    def test_signed_windows_and_halo_expressions(self):
        rows = ["LAYOUT WINDOW -9 -3 +4 +8", "LAYOUT WINDEL CELL Leaf HALO (5 - 2)",
                "LAYOUT WINDOW CELL Top HALO OVER +2", "LAYOUT WINDEL -1 0 2 4"]
        src = " ".join(rows)
        tree, _ = self.trees(src)
        self.assertEqual([n.source_text for n in tree.statements], rows)
        self.check(src)

    def test_recovery_before_coordinate_command(self):
        tail = "LAYOUT WINDEL -1 0 +2 4"
        for mode in ("WINDOW", "WINDEL"):
            for field in ("CELL Leaf HALO", "CELL Leaf HALO -", "CELL Leaf HALO 2 *",
                          'CELL Leaf HALO "3"', "CELL Leaf HALO [ tmp = 2 ]",
                          "CELL Leaf BY LAYER [ tmp = 2 ]", "LAYER [ tmp = 2 ]", "LAYER Wire +"):
                prefix = "LAYOUT " + mode + " " + field
                with self.subTest(prefix=prefix):
                    src = prefix + " " + tail
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual(len(diagnostics), 1)
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertIsInstance(kept, ast.Directive)
                    self.assertEqual((bad.source_text, kept.source_text), (prefix, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.assertEqual(json.loads(self.native(src, "--ast")), json.loads(json.dumps(tree.to_dict(False))))
