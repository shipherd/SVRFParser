"""Check the complete AUTOSTART listing in the configured local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser.lexer import Lexer
from svrf_parser.tokens import TokenType as T
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmYsAutostart(CrossParserChecks):
    def test_listing_one(self):
        title = "DFM YS AUTOSTART"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={title}))[title]
        match = re.fullmatch(
            r"\s*(DFM\s+YS\s+AUTOSTART\s+(\w+)\s+(\w+)\s+(\w+))\s+"
            r"(TVF\s+FUNCTION\s+(\w+)\s*(\[\s*/\*.*?\*/\s*\]))\s*", src, re.I | re.S)
        self.assertIsNotNone(match)
        self.assertTrue(match[2] == match[6], "Expected a forward reference")

        tokens = [t for t in Lexer(src).tokens() if t.type not in {T.NEWLINE, T.EOF}]
        self.assertEqual([t.type for t in tokens], [T.IDENT] * 9 + [T.TVF_BODY])
        for token, group in zip(tokens[3:6] + tokens[8:], (2, 3, 4, 6, 7), strict=True):
            self.assertEqual((token.offset, token.end_offset), match.span(group))
            self.assertTrue(token.raw == match[group], "Operand or opaque TVF body changed")

        _, roots = self.trees(src)
        self.check_diagnostics(src, [("validation.support.limited_feature", "warning", *match.span(5))])
        for tree in roots:
            use, definition = tree["statements"]
            self.assertEqual((use["type"], use["keywords"], offsets(use)), ("Directive", title.split(), match.span(1)))
            for arg, group in zip(use["arguments"], (2, 3, 4), strict=True):
                self.assertEqual((arg["type"], offsets(arg)), ("TraceName", match.span(group)))
                self.assertTrue(arg["name"] == match[group], "Name case or procedure order changed")
            self.assertEqual((definition["type"], definition["keywords"], offsets(definition)),
                             ("Directive", ["TVF", "FUNCTION"], match.span(5)))
            self.assertTrue(definition["arguments"] == [match[6], match[7]], "TVF wrapper changed")
