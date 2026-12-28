"""Statement ownership around the two required PEX DEF PORT MAP names."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX DEF PORT MAP"


class PexPortEdgeTests(CrossParserChecks):
    def test_keyword_names_before_prefix_operation(self):
        for names in ('"AND" "LAYER"', "pOrT::Map Layer::Copy", "Series Width"):
            for tail in ("AND A PEX::B", "AND A > 1", "NOT INSIDE A B", "WITH WIDTH A < 2", 'NET A "n"'):
                with self.subTest(names=names, tail=tail):
                    body = HEAD + " " + names
                    tree, _ = self.trees(body + " " + tail)
                    mapping, kept = tree.statements
                    self.assertEqual((mapping.source_text, kept.source_text), (body, tail))
                    self.assertEqual([arg.source_text for arg in mapping.arguments], names.split())

    def check_recovery(self, partial, gap, tail, site):
        src = partial + gap + tail
        start = len(partial + gap)
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(site))])
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (partial, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            first, last = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((first["type"], offsets(first)), ("ErrorNode", (0, len(partial))))
            self.assertEqual((last["type"], offsets(last)), (type(kept).__name__, (start, len(src))))

    def test_missing_names_before_operation(self):
        for gap in (" ", "\n"):
            self.check_recovery(HEAD, gap, "A AND B C", "A")
            self.check_recovery(HEAD + " PinA", gap, "WITH WIDTH A < 2", "WITH")

    def test_following_operation_keeps_its_input(self):
        for tail in ("A NOT INSIDE B", "A AND B CONNECTED", "A AND > 1", "A WITH WIDTH < 2", 'A NET "n"',
                     "(A) AREA < 2", "A COPY"):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, gap=gap):
                    body = HEAD + " PinA Width"
                    tree, _ = self.trees(body + gap + tail)
                    self.assertEqual([n.source_text for n in tree.statements], [body, tail])
                    for partial in (HEAD, HEAD + " PinA"):
                        self.check_recovery(partial, gap, tail, tail[0])
