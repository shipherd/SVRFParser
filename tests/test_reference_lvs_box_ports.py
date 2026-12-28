"""Black-box port mappings and preservation in the optional reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


def port_rows(src):
    for line in src.splitlines():
        row = line.partition("//")[0].strip()
        if re.fullmatch(r"LVS BLACK BOX PORT(?:[ \t]+\w+){3}", row, re.I):
            yield row


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceLvsBoxPorts(CrossParserChecks):
    def test_complete_port_mappings(self):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        head = "LVS BLACK BOX PORT"
        for title, index, count in (("LVS BOX", 6, 1), (head + " DEPTH", 1, 2)):
            with self.subTest(title=title, index=index):
                (_, blocks), = reference_pages(root, titles={title})
                src = blocks[index-1]
                self.check(src)
                tree, _ = self.trees(src)
                ports = [n for n in tree.statements if isinstance(n, ast.Directive) and n.keywords == head.split()]
                rows = list(port_rows(src))
                self.assertEqual(len(rows), count)
                for node, row in zip(ports, rows, strict=True):
                    self.assertEqual([arg.source_text for arg in node.arguments], row.split()[-3:])

    def test_port_rows_in_synthetic_context(self):
        title = "LVS BLACK BOX PORT"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={title})
        # The first block omits declarations. Exercise only its complete port rows.
        rows = list(port_rows(blocks[0]))
        self.assertEqual(len(rows), 2)
        for i, row in enumerate(rows):
            with self.subTest(index=i):
                pad, label, wire = row.split()[-3:]
                prefix = (f"LAYER {pad} 81\nLAYER {label} 82\nLAYER {wire} 83\n"
                          f"TEXT LAYER {label}\nLVS BOX BLACK UnitA\n")
                src = prefix + f"CONNECT {wire}\n" + row
                self.check(src)
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[-1].source_text, row)
                self.check(prefix + row, "semantic.lvs_box.not_connected", wire)

    def test_preserve_box_ports(self):
        title = "LVS PRESERVE BOX PORTS"
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        (_, blocks), = reference_pages(root, titles={title})
        src, = blocks
        self.check(src)
        tree, _ = self.trees(src)
        box, directive = tree.statements
        self.assertEqual(box.keywords, ["LVS", "BOX"])
        self.assertIsInstance(directive, ast.Directive)
        self.assertEqual(directive.keywords, title.split())
        row = re.search(r"(?im)^(LVS\s+PRESERVE\s+BOX\s+PORTS)\s+(NO)\b", src)
        self.assertIsNotNone(row)
        self.assertEqual((directive.start_offset, directive.end_offset), row.span())
        option, = directive.arguments
        self.assertIsInstance(option, ast.GeometryOption)
        self.assertEqual((option.kind, option.arguments), (row[2].upper(), []))
        self.assertEqual((option.start_offset, option.end_offset), row.span(2))
