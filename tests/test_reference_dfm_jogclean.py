"""Check the local worked examples without shipping reference text."""

import os
from pathlib import Path
import re
import unittest

from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.reference_worked import reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "local reference not configured")
class DfmJogcleanReference(CrossParserChecks):
    def test_worked_blocks(self):
        title = "DFM JOGCLEAN"
        (_, blocks), = reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles={title})
        self.assertEqual(len(blocks), 4)
        for index, src in enumerate(blocks, 1):
            with self.subTest(block=index):
                words = list(re.finditer(r"\S+", src))
                self.assertEqual(len(words), 8 if index == 4 else 7)
                _, roots = self.trees(src)
                for root in roots:
                    op, = root["statements"]
                    self.assertEqual((op["type"], op["op"], op["constraints"]), ("DRCOp", title, []))
                    self.assertEqual(offsets(op), (words[0].start(), words[-1].end()))
                    layer, = op["operands"]
                    self.assertEqual((layer["type"], offsets(layer)), ("LayerRef", words[2].span()))
                    self.assertTrue(layer["name"] == words[2][0].upper())
                    expected = ["JOGX", "JOGY"] + (["ADJACENT"] if index == 4 else [])
                    self.assertEqual([m["kind"] for m in op["modifiers"]], expected)
                    for i, option in zip((3, 5, 7), op["modifiers"]):
                        self.assertEqual(option["type"], "GeometryOption")
                        if i == 7:
                            self.assertEqual((offsets(option), option["arguments"]), (words[i].span(), []))
                        else:
                            value, = option["arguments"]
                            token = words[i+1]
                            self.assertEqual(offsets(option), (words[i].start(), token.end()))
                            self.assertEqual((value["type"], offsets(value)), ("NumberLiteral", token.span()))
                            self.assertTrue(value["value"] == float(token[0]))
                self.check(f"LAYER {words[2][0]} 17\n" + src)
