"""Check only complete point report decks from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


HEAD = "PEX REPORT POINT2POINT"
DECKS = {HEAD: (5, 6, 9)}
VALIDATE = DECKS
WORD = re.compile(r'//[^\r\n]*|"[^"\r\n]*"|\S+')


def _rows(src):
    for line in re.finditer(r"[^\r\n]+", src):
        words = [m for m in WORD.finditer(src, *line.span()) if not m[0].startswith("//")]
        if words:
            yield words


def _complete(rows):
    # Mixed blocks contain external point records after their directives.
    heads = [[word[0].upper() for word in row[:3]] for row in rows]
    return (heads.count(HEAD.split()) == 1
            and all(h == HEAD.split() or h[:2] == ["PEX", "NETLIST"] for h in heads))


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferencePexPointReport(CrossParserChecks):
    def test_complete_decks(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        blocks = pages[HEAD]
        complete = tuple(i for i, src in enumerate(blocks, 1) if _complete(list(_rows(src))))
        self.assertEqual(complete, DECKS[HEAD])
        for i in complete:
            with self.subTest(index=i):
                src = blocks[i-1]
                rows = list(_rows(src))
                _, roots = self.trees(src)
                self.check_diagnostics(src, [])
                for root in roots:
                    for node, words in zip(root["statements"], rows, strict=True):
                        self.check_row(src, node, words)

    def check_span(self, src, node, first, last):
        start, end = first.start(), last.end()
        self.assertEqual(offsets(node), (start, end))
        site = node.get("span", node)
        for pos, prefix in ((start, ""), (end, "end_")):
            expected = src.count("\n", 0, pos) + 1, pos - src.rfind("\n", 0, pos)
            self.assertEqual((site[prefix+"line"], site[prefix+"col"]), expected)

    def check_option(self, src, option, word):
        self.assertEqual(option["type"], "GeometryOption")
        self.assertEqual(option["kind"], word[0].upper())
        self.assertFalse(option["arguments"])
        self.check_span(src, option, word, word)

    def check_row(self, src, node, words):
        self.assertEqual(node["type"], "Directive")
        self.check_span(src, node, words[0], words[-1])
        report = words[1][0].upper() == "REPORT"
        self.assertEqual(node["keywords"], HEAD.split() if report else ["PEX", "NETLIST"])
        if report:
            self.assertEqual(len(words), 7)
            pairs, result, *options = node["arguments"]
            for name, word in zip((pairs, result), words[3:5], strict=True):
                self.assertEqual(name["type"], "TraceName")
                self.assertTrue(name["name"] == word[0])
                self.check_span(src, name, word, word)
            key, choice = words[5:]
            if key[0].upper() == "SAMEPORT":
                self.assertIn(choice[0].upper(), {"OPEN", "SHORT"})
                port, = options
                self.assertEqual((port["type"], port["kind"]), ("GeometryOption", "SAMEPORT"))
                self.check_span(src, port, key, choice)
                value, = port["arguments"]
                self.check_option(src, value, choice)
                return
            self.assertEqual([key[0].upper(), choice[0].upper()], ["SOURCENAMES", "CALIBREVIEW"])
        else:
            self.assertEqual(len(words), 5)
            path, *options = node["arguments"]
            self.assertEqual(path["type"], "StringLiteral")
            self.assertTrue(path["value"] == words[2][0][1:-1])
            self.check_span(src, path, words[2], words[2])
        for option, word in zip(options, words[-2:], strict=True):
            self.check_option(src, option, word)
