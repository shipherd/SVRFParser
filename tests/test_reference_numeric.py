"""Independently read the two numeric tables and the Variable examples from a local reference."""

from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, parse
from svrf_parser.numeric_expression import FUNCTIONS
from tests.reference_worked import DECKS, ExampleBlocks
from tests.test_numeric_expressions import DISTANCE, DIST_ERR, VALUES, errors


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


@unittest.skipUnless(os.environ.get("SVRF_MANUAL_ROOT"), "local reference not configured")
class NumericReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        topics = json.loads((root/"toc.json").read_text(encoding="utf-8-sig"))["topics"]
        cls.pages = {}
        while topics:
            t = topics.pop()
            topics.extend(t.get("children", ()))
            if t["title"] in {"Numeric Expressions", "Variable"}:
                cls.pages[t["title"]] = (root/t["href"].replace("\\", "/")).read_text(encoding="utf8")

    def test_operator_groups_and_function_arities(self):
        table = Tables()
        table.feed(self.pages["Numeric Expressions"])
        self.assertEqual([r[0].split() for r in table.rows if len(r)>1 and r[1] in {"unary", "binary"}],
                         [["+", "-", "!", "~"], ["*", "/", "^", "%"], ["+", "-"]])
        signatures = {}
        for row in table.rows:
            if row and (m := re.fullmatch(r"([A-Z]+)\(([^()]*)\)", "".join(row[0].split()))):
                signatures[m[1]] = len(m[2].split(","))
        self.assertEqual(signatures, {name: n for name, (n, _) in FUNCTIONS.items()})
        self.assertTrue(all(any(e.upper().startswith(name+"(") for e in VALUES) for name in signatures))

    def test_variable_environment_and_arithmetic_fragment(self):
        blocks = ExampleBlocks()
        blocks.feed(self.pages["Variable"])
        index, = DECKS["VARIABLE"]
        src = "".join(blocks.blocks[index-1])
        head, name, source = src.split()
        n, = parse(src, strict=True).statements
        self.assertIsInstance(n, ast.VariableDef)
        self.assertEqual((head.upper(), n.name, source.upper(), n.environment, n.values),
                         ("VARIABLE", name.upper(), "ENVIRONMENT", True, []))
        self.assertEqual(errors(src), [])
        # The ellipsis in the first block prevents grading it as a complete deck.
        prefix = "".join(blocks.blocks[0]).split("...", 1)[0].strip()
        pattern = (r"VARIABLE\s+(\w+)\s+([\d.]+)\s+VARIABLE\s+(\w+)\s+"
                   r"\(\s*\1\s*-\s*([\d.]+)\s*\)\s*\*\s*([\d.]+)\s*/\s*([\d.]+)")
        m = re.fullmatch(pattern, prefix, re.I)
        self.assertIsNotNone(m)
        value = (float(m[2])-float(m[4]))*float(m[5])/float(m[6])
        for step in (-.01, .01):
            arg = f"({m[3]} - {value+step})"
            self.assertEqual(errors(prefix+"\n"+DISTANCE+arg), [(DIST_ERR, arg)] if step>0 else [])
