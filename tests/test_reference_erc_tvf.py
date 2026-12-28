"""Full standalone ERC TVF listing from the configured local reference."""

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
class ReferenceErcTvf(CrossParserChecks):
    def test_listing_one(self):
        title = "ERC TVF"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        src, = dict(reference_pages(root, titles={title}))[title]

        # Locate the complete rows independently, treating the entire script as one field.
        rows = []
        end = 0
        for word in re.finditer(r"\[\s*/\*.*?\*/\s*\]|\w+", src, re.S):
            gap = src[end:word.start()]
            self.assertFalse(gap.strip())
            if not rows or "\n" in gap:
                rows.append([])
            rows[-1].append(word)
            end = word.end()
        self.assertFalse(src[end:].strip())
        self.assertEqual(list(map(len, rows)), [5, 4, 6, 6, 5, 5, 5, 5])
        self.assertTrue(rows[0][3][0] == rows[1][2][0], "Expected a forward reference")
        body = rows[1][-1]
        self.assertTrue(body[0].startswith("["))
        tokens = [t for t in Lexer(src).tokens() if t.type not in {T.NEWLINE, T.EOF}]
        for token, word in zip(tokens, (w for row in rows for w in row), strict=True):
            self.assertEqual(token.type, T.TVF_BODY if word is body else T.IDENT)
            self.assertEqual((token.offset, token.end_offset), word.span())
            self.assertTrue(token.raw == word[0])

        def span(words):
            return words[0].start(), words[-1].end()

        def location(pos):
            return src.count("\n", 0, pos) + 1, pos - src.rfind("\n", 0, pos)

        def site(node, kind, words):
            a, b = span(words)
            self.assertEqual((node["type"], offsets(node)), (kind, (a, b)))
            loc = node.get("span", node)
            self.assertEqual((loc["line"], loc["col"], loc["end_line"], loc["end_col"]),
                             (*location(a), *location(b)))

        def option(node, words):
            site(node, "GeometryOption", words)
            self.assertEqual(node["arguments"], [])
            self.assertTrue(node["kind"] == " ".join(w[0].upper() for w in words))

        def name(node, word):
            site(node, "TraceName", [word])
            self.assertTrue(node["name"] == word[0])

        _, roots = self.trees(src)
        self.check_diagnostics(src, [("validation.support.limited_feature", "warning", *span(rows[1]))])
        for tree in roots:
            use, declaration, push, database, *traces = tree["statements"]
            for node, row, head in zip((use, declaration, push, database), rows[:4],
                                       (title, "TVF FUNCTION", "LVS PUSH DEVICES", "MASK SVDB DIRECTORY"), strict=True):
                site(node, "Directive", row)
                self.assertEqual(node["keywords"], head.split())
                self.assertEqual([w[0].upper() for w in row[:len(head.split())]], head.split())
            for arg, word in zip(use["arguments"], rows[0][2:], strict=True):
                name(arg, word)
            self.assertTrue(declaration["arguments"] == [rows[1][2][0], body[0]])
            mode, = push["arguments"]
            option(mode, rows[2][3:])
            path, *flags = database["arguments"]
            site(path, "StringLiteral", rows[3][3:4])
            self.assertTrue(path["value"] == rows[3][3][0])
            for flag, word in zip(flags, rows[3][4:], strict=True):
                option(flag, [word])
            self.assertIn("CCI", [flag["kind"] for flag in flags])
            for trace, row in zip(traces, rows[4:], strict=True):
                self.assertEqual([w[0].upper() for w in row[:2]], ["TRACE", "PROPERTY"])
                site(trace, "TraceProperty", row)
                self.assertTrue(trace["device"] == row[2][0])
                selector = trace["selector"]
                site(selector, "DeviceSelector", row[2:3])
                self.assertIsNone(selector["component_subtype"])
                name(selector["component_type"], row[2])
                for arg, word, role in zip(trace["args"], row[3:], ("SOURCE", "LAYOUT"), strict=True):
                    site(arg, "TraceField", [word])
                    self.assertEqual(arg["kind"], role)
                    self.assertIsNone(arg["parameter"])
                    name(arg["value"], word)
