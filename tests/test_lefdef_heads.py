"""Malformed LEFDEF controls must not turn into generic DFM operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PREFIX = "DFM LEFDEF "
HEAD = PREFIX + "WARNING LIMIT"


class LefdefHeads(CrossParserChecks):
    def assert_recovery(self, bad, site, gap="", following=""):
        src = bad + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        error = tree.statements[0]
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(error.source_text, bad)
        at = src.index(site)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics],
                         [("parser.parse_error", at, at + len(site))])
        self.assertEqual([s.source_text for s in tree.statements[1:]], [following] if following else [])
        self.check_diagnostics(src, [("validation.parse_error", "error", at, at + len(site))])
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [(type(s).__name__, (s.start_offset, s.end_offset)) for s in tree.statements])

    def test_bad_heads(self):
        for tail, site in (("WARNING", "WARNING"), ("WARNING 41", "41"),
                           ("WARNING LIMITS 41", "LIMITS"), ('WARNING "LIMIT" 41', '"LIMIT"'),
                           ("WARNINGS LIMIT 41", "WARNINGS"), ('"WARNING" LIMIT 41', '"WARNING"'),
                           ("WARNING::Mode LIMIT 41", "::"), ("WARNING LIMIT::Mode 41", "::"),
                           ("LIMIT WARNING 41", "LIMIT"), ("ERROR LIMIT 41", "ERROR")):
            with self.subTest(tail=tail):
                self.assert_recovery(PREFIX + tail, site)

    def test_following_statement(self):
        for bad, site in ((PREFIX + "WARNING LIMITS 41", "LIMITS"),
                          ("dFm\nLeFdeF /* gap */ eRrOr\nLiMit + 41", "eRrOr")):
            for gap in (" ", " // break\r\n "):
                for following in ("Out::A = COPY 9", "Next { COPY 3 }", "LAYER Wire 17",
                                  "COPY 2", "1 AND 2", "1 NOT INSIDE 2", "(1) AND 2", HEAD + " 37"):
                    with self.subTest(bad=bad, gap=gap, following=following):
                        self.assert_recovery(bad, site, gap, following)

    def test_incomplete_head_before_definition(self):
        for following, site in (("LIMITS = COPY 9", "LIMITS"), ("LIMIT::Group = COPY 2", "LIMIT"),
                                ("Other { COPY 3 }", "Other")):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    self.assert_recovery(PREFIX + "WARNING", site, gap, following)

    def test_unrelated_operations(self):
        for tail in ("Mode 41", "ErrorFlag LIMIT 41", "Limit::Mode 41"):
            with self.subTest(tail=tail):
                tree, _ = self.trees(PREFIX + tail)
                op, = tree.statements
                self.assertIsInstance(op, ast.DRCOp)
                self.assertEqual(op.op, "DFM LEFDEF")

    def test_exact_head(self):
        tree, _ = self.trees("dFm\nLeFdeF /* gap */ wArNiNg\nLiMit 41")
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.check(HEAD, "semantic.directive.missing_argument", HEAD)
        self.check(HEAD + " 0", "semantic.directive.invalid_value", "0")
