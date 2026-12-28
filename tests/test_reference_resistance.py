"""Resistance and connectivity examples from the optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


# CONNECTION 4 is the CONNECT setup; 5 and 7 are netlist excerpts.
_EXAMPLES = {
    "RESISTANCE CONNECTION": (1, 2, 3, 6, 8),
    "RESISTANCE DEVICE_SEED": (1, 2),
    "RESISTANCE RHO": (1,),
    "RESISTANCE SHEET": (1,),
}
_CONNECT = re.compile(r"CONNECT\s+(\w+)\s+(\w+)(?:\s+BY\s+(\w+))?", re.I)
_NUMBER = r"(?:\d*\.\d+|\d+)"
_RESISTANCE = re.compile(
    r"(RESISTANCE\s+(?:CONNECTION\s+(?:(?:\w+\s+\w+\s+)?VIANAME\s+\w+|\w+\s+\w+)"
    r"|DEVICE_SEED\s+\w+\s+\w+|(?:RHO|SHEET)\s+\w+))"
    rf"\s+(\[\s*{_NUMBER}\s+{_NUMBER}\s*\])", re.I)


class ResistanceBoundaryTests(CrossParserChecks):
    def test_literal_names_in_connect(self):
        for tail, layers, via in (
            ("A\nRESISTANCE", ["A", "RESISTANCE"], None),
            ("A RESISTANCE SHEET B", ["A", "RESISTANCE", "SHEET", "B"], None),
            ('"RESISTANCE" B RESISTANCE::C', ["RESISTANCE", "B", "RESISTANCE::C"], None),
            ("A B BY RESISTANCE", ["A", "B"], "RESISTANCE"),
        ):
            with self.subTest(tail=tail):
                src = "CONNECT " + tail
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual((node.layers, node.via_layer, node.end_offset), (layers, via, len(src)))

    def test_via_before_split_directive_head(self):
        prefix = "SCONNECT A B BY RESISTANCE"
        tree, _ = self.trees(prefix + "\nRESISTANCE\nSHEET A [3 7]")
        connect, directive = tree.statements
        self.assertEqual((connect.soft, connect.via_layer, connect.end_offset), (True, "RESISTANCE", len(prefix)))
        self.assertEqual(directive.start_offset, len(prefix) + 1)
        self.assertEqual(directive.keywords, ["RESISTANCE", "SHEET"])

    def test_directive_after_literal(self):
        for kind, operands in (
            ("SHEET", "A"), ("RHO", "B"), ("DEVICE_SEED", "A B"),
            ("CONNECTION", "A B"), ("CONNECTION", "VIANAME V"), ("CONNECTION", "A B VIANAME V"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(kind=kind, operands=operands, gap=gap):
                    prefix = "CONNECT A RESISTANCE"
                    src = prefix + gap + f"resistance {kind} {operands} [3 7]"
                    tree, _ = self.trees(src)
                    connect, directive = tree.statements
                    self.assertEqual((connect.layers, connect.end_offset), (["A", "RESISTANCE"], len(prefix)))
                    self.assertEqual(directive.start_offset, len(prefix) + len(gap))
                    self.assertEqual(directive.keywords, ["RESISTANCE", kind])
                    self.assertEqual(directive.arguments[:-1], operands.split())
                    self.assertIsInstance(directive.arguments[-1], ast.OperationClause)


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ResistanceReferenceTests(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        cls.pages = dict(reference_pages(root, titles=_EXAMPLES))

    def listings(self):
        for title, indices in _EXAMPLES.items():
            for index in indices:
                yield title, index, self.pages[title][index - 1]

    def check_listing(self, src, title):
        # A comment in the first listing contains an entire alternative directive.
        rows = list(re.finditer(r"(?m)^[ \t]*([^/\s][^/\r\n]*?)[ \t]*(?://.*)?\r?$", src))
        tree, _ = self.trees(src)
        self.assertEqual(len(tree.statements), len(rows))
        heads = []
        missing = []
        for node, row in zip(tree.statements, rows, strict=True):
            self.assertEqual((node.start_offset, node.end_offset), row.span(1))
            if connect := _CONNECT.fullmatch(src, *row.span(1)):
                heads.append("CONNECT")
                self.assertIsInstance(node, ast.Connect)
                self.assertEqual((node.soft, node.abut_also, node.link_name), (False, False, None))
                self.assertEqual(node.layers, [connect[1].upper(), connect[2].upper()])
                self.assertEqual(node.via_layer, connect[3].upper() if connect[3] else None)
                for group in (1, 2, 3):
                    if not connect[group]:
                        continue
                    site = node.via_site() if group == 3 else node.layer_site(group - 1)
                    self.assertEqual((site.start_offset, site.end_offset), connect.span(group))
                    kind = "via" if group == 3 else "layer"
                    missing.append(("semantic.connect.unknown_" + kind, "error", *connect.span(group)))
                continue

            resistance = _RESISTANCE.fullmatch(src, *row.span(1))
            self.assertIsNotNone(resistance)
            family, kind, *names = resistance[1].upper().split()
            heads.append(f"{family} {kind}")
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, [family, kind])
            self.assertIsNone(node.property_block)
            *operands, pair = node.arguments
            self.assertTrue(all(type(v) is str for v in operands) and operands == names)
            self.assertIsInstance(pair, ast.OperationClause)
            self.assertEqual((pair.start_offset, pair.end_offset), resistance.span(2))
            self.assertTrue(pair.text == " ".join(resistance[2].split()))

        self.assertIn(title, heads)
        self.check_diagnostics(src, missing)

    def test_complete_listings(self):
        for title, index, src in self.listings():
            with self.subTest(topic=title, block=index):
                self.check_listing(src, title)

    def check_setup(self, src):
        self.check_listing(src, "CONNECT")
        layers = dict.fromkeys(name for row in _CONNECT.finditer(src) for name in row.groups() if name)
        declarations = "".join(f"LAYER {name} {i}\n" for i, name in enumerate(layers, 1))
        self.check(declarations + src)

    def test_connect_setup(self):
        self.check_setup(self.pages["RESISTANCE CONNECTION"][3])

    def test_separate_setup_and_directives(self):
        # Check both parts independently, keeping adjacent resistance directives together.
        count = 0
        for title, index, src in self.listings():
            if not re.match(r"\s*CONNECT\b", src, re.I):
                continue
            count += 1
            first = re.search(r"(?im)^[ \t]*RESISTANCE\b", src)
            self.assertIsNotNone(first)
            with self.subTest(topic=title, block=index, part="setup"):
                self.check_setup(src[:first.start()])
            with self.subTest(topic=title, block=index, part="directives"):
                self.check_listing(src[first.start():], title)
        self.assertEqual(count, 6)
