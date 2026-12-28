"""Check optimizer declarations in the optional worked listings."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


TITLE = "DFM SPEC FILL OPTIMIZER"
_DECLARATION = re.compile(
    r"DFM\s+SPEC\s+FILL\s+OPTIMIZER\s+(?P<name>\w+)\s+(?P<inputs>\w+(?:\s+\w+)*)\s*"
    r"(?P<formula>\[[^\]]+\])\s*(?P<bound>(?P<op>[<>]=?)\s*(?P<value>[\d.]+))"
    r"(?:\s+(?P<tomax>TOMAX))?(?:\s+(?P<window>WINDOW\s+(?P<size>[\d.]+)))?"
    r"(?:\s+(?P<inside>INSIDE\s+OF\s+LAYER(?:\s+BY\s+POLYGON)?\s+(?P<layer>\w+)))?", re.I)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferenceDfmSpecOptimizer(CrossParserChecks):
    def test_worked_listings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cases = {TITLE: {1: 0, 2: 0, 3: 3}, "DFM SPEC FILL": {17: 2, 18: 2, 21: 1}}
        pages = dict(reference_pages(root, titles=cases.keys()))
        self.assertEqual(len(pages[TITLE]), 3)
        for title, counts in cases.items():
            for index, count in counts.items():
                with self.subTest(title=title, index=index):
                    src = pages[title][index-1]
                    tree, _ = self.trees(src)
                    nodes = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == TITLE.split()]
                    self.assertEqual(len(nodes), count)
                    self.assertGreater(len(tree.statements), count)
                    for node, match in zip(nodes, _DECLARATION.finditer(src), strict=True):
                        self.check_declaration(node, match)

    def check_declaration(self, node, match):
        def span(x, group):
            self.assertEqual((x.start_offset, x.end_offset), match.span(group))
            self.assertEqual(x.source_text, match[group])

        self.assertEqual((node.start_offset, node.end_offset), match.span())
        name, *args = node.arguments
        self.assertIsInstance(name, ast.TraceName)
        self.assertEqual(name.name, match["name"])
        span(name, "name")
        for token in re.finditer(r"\w+", match["inputs"]):
            layer = args.pop(0)
            self.assertIsInstance(layer, ast.LayerRef)
            self.assertEqual(layer.name, token[0].upper())
            self.assertEqual((layer.start_offset, layer.end_offset),
                             tuple(match.start("inputs")+pos for pos in token.span()))
        formula, bound, *opts = args
        self.assertIsInstance(formula, ast.BracketExpr)
        span(formula, "formula")
        ratio, = formula.items
        self.assertIsInstance(ratio, ast.BinaryOp)
        self.assertEqual((ratio.op, ratio.left.op, ratio.right.name), ("/", "+", "AREA"))
        self.assertEqual(ratio.left.right.args[0].name, "_FILL_")
        self.assertEqual(ratio.left.left.args[0].name, match["inputs"].split()[0].upper())
        self.assertIsInstance(bound, ast.Constraint)
        span(bound, "bound")
        span(bound.value, "value")
        self.assertEqual((bound.op, bound.value.value), (match["op"], float(match["value"])))
        groups = [key for key in ("tomax", "window", "inside") if match[key]]
        for opt, key in zip(opts, groups, strict=True):
            self.assertIsInstance(opt, ast.GeometryOption)
            span(opt, key)
            if key == "tomax":
                self.assertEqual((opt.kind, opt.arguments), ("TOMAX", []))
            elif key == "window":
                size, = opt.arguments
                self.assertEqual((opt.kind, size.value), ("WINDOW", float(match["size"])))
                span(size, "size")
            else:
                layer, = opt.arguments
                self.assertEqual(opt.kind, " ".join(match[key].upper().split()[:-1]))
                self.assertEqual(layer.name, match["layer"].upper())
                span(layer, "layer")
