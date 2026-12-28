"""Check only complete SVRF statements in the optional netlist reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast, pex_netlist_pairs
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import reference_pages


GLOBAL = "PEX NETLIST GLOBAL NETS"
GROUND = "PEX NETLIST GROUNDLAYER"
MOSFET = "PEX NETLIST MOSFET PROPERTY"
VIA = "PEX NETLIST VIA DEVICE"
VALIDATE = {GROUND: (1,), MOSFET: (2,), VIA: (2,)}
DECKS = {GLOBAL: (1,), **VALIDATE}
COUNTS = {GLOBAL: 2, GROUND: 2, MOSFET: 4, VIA: 6}


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class ReferencePexNetlistPairs(CrossParserChecks):
    def test_complete_statements(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=DECKS))
        self.assertEqual(set(pages), set(DECKS))
        for title, indices in DECKS.items():
            blocks = pages[title]
            head = title.split()
            selected = tuple(i for i, src in enumerate(blocks, 1)
                             if src.upper().split()[:len(head)] == head)
            self.assertEqual(selected, indices)
            for index in indices:
                with self.subTest(title=title, index=index):
                    src = blocks[index-1]
                    words = list(re.finditer(r"\S+", src))
                    fields = words[len(head):]
                    self.assertEqual(len(fields), COUNTS[title])
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head)
                    self.assertEqual((node.start_offset, node.end_offset), (words[0].start(), words[-1].end()))
                    self.assertEqual(node.source_text, src[words[0].start():words[-1].end()])
                    roles = []
                    for i, (arg, word) in enumerate(zip(node.arguments, fields, strict=True)):
                        layer = title in (GROUND, VIA) and i % 2 == 0
                        roles.append(("layer" if layer else "literal", arg))
                        self.assertIsInstance(arg, ast.LayerRef if layer else ast.TraceName)
                        self.assertEqual(arg.name, word[0].upper() if layer else word[0])
                        self.assertEqual((arg.start_offset, arg.end_offset), word.span())
                        self.assertEqual((arg.line, arg.col, arg.end_line, arg.end_col),
                                         (1, word.start()+1, 1, word.end()+1))
                        self.assertEqual(arg.source_text, word[0])
                    self.assertEqual(list(pex_netlist_pairs.fields(node)), roles)
                    want = [("semantic.pex.global_exclude", "error", *m.span()) for m in fields] if title == GLOBAL else []
                    self.assertEqual(not want, index in VALIDATE.get(title, ()))
                    self.check_diagnostics(src, want)
                    if title == GLOBAL:
                        self.check(src + "\nPEX EXTRACT EXCLUDE " + " ".join(m[0] for m in fields))
