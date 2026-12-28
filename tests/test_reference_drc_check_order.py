"""Check complete DRC scheduling listings against independently scanned fields."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


PRIORITY = "DRC PRIORITIZE CHECK"
TERMINATE = "DRC TERMINATE EXECUTIVE CHECK"
LISTINGS = {PRIORITY: (PRIORITY, TERMINATE), TERMINATE: (TERMINATE,)}
ROW = re.compile(r"[ \t]*(DRC[ \t]+(?:PRIORITIZE|TERMINATE[ \t]+EXECUTIVE)[ \t]+CHECK)"
                 r"[ \t]+(\w+)[ \t]*", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDrcCheckOrder(CrossParserChecks):
    def test_complete_listings(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=LISTINGS))
        self.assertEqual(pages.keys(), LISTINGS.keys())
        for title, heads in LISTINGS.items():
            # The second termination block is execution output, not a deck.
            self.assertEqual(len(pages[title]), 2 if title == TERMINATE else 1)
            with self.subTest(topic=title, block=1):
                src = pages[title][0]
                rows = []
                for line in re.finditer(r"[^\r\n]+", src):
                    row = ROW.fullmatch(src, *line.span())
                    self.assertIsNotNone(row)
                    rows.append(row)
                self.assertEqual([" ".join(row[1].upper().split()) for row in rows], list(heads))
                if title == PRIORITY:
                    self.assertTrue(rows[0][2] == rows[1][2])
                _, roots = self.trees(src)
                self.check_diagnostics(src, [])
                for root in roots:
                    for node, head, row in zip(root["statements"], heads, rows, strict=True):
                        self.assertEqual((node["type"], node["keywords"]), ("Directive", head.split()))
                        self.check_site(node, src, row.start(1), row.end(2))
                        arg, = node["arguments"]
                        self.assertEqual(arg["type"], "StringLiteral")
                        self.assertTrue(arg["value"] == row[2])
                        self.check_site(arg, src, *row.span(2))

    def check_site(self, node, src, start, end):
        self.assertEqual(offsets(node), (start, end))
        span = node.get("span", node)
        for prefix, pos in (("", start), ("end_", end)):
            self.assertEqual((span[prefix+"line"], span[prefix+"col"]),
                             (1+src.count("\n", 0, pos), pos-src.rfind("\n", 0, pos)))
