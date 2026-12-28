"""Cross-check reduction directives and programs against the optional manual."""

import os
from pathlib import Path
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import REDUCTION_EXAMPLES, chapter_blocks, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceReduction(CrossParserChecks):
    def test_dictionary_programs(self):
        pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=REDUCTION_EXAMPLES))
        programs = {
            "": (3, 6), "PARALLEL BIPOLAR": (3, 5), "PARALLEL CAPACITORS": (3, 3),
            "PARALLEL DIODES": (2, 2), "PARALLEL MOS": (6, 8), "PARALLEL RESISTORS": (3, 5),
            "SERIES CAPACITORS": (1, 1), "SERIES MOS": (2, 4), "SERIES RESISTORS": (3, 5),
            "SPLIT GATES": (2, 4),
        }
        for topic, indices in REDUCTION_EXAMPLES.items():
            for i in indices:
                with self.subTest(topic=topic, index=i):
                    src = pages[topic][i-1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    if topic == "LVS REDUCE" and i in {2, 4}:
                        modes = ["PARALLEL", "PARALLEL"] if i == 2 else ["PARALLEL", "SERIES", "PARALLEL"]
                        self.assertEqual([n.arguments[1].kind for n in tree.statements], modes)
                        self.assertTrue(all(isinstance(n.arguments[0], ast.DeviceSelector) for n in tree.statements))
                        continue
                    directive, = tree.statements
                    self.assertEqual(directive.keywords, topic.split())
                    block = directive.property_block
                    if topic == "LVS REDUCE SERIES MOS" and i == 1:
                        self.assertIsNone(block)
                        continue
                    self.assertEqual(directive.arguments[-1], block.source_text)
                    self.assertEqual([c.kind for c in block.controls], ["EFFECTIVE"])
                    self.assertEqual((len(block.properties), len(block.body)), programs[topic.removeprefix("LVS REDUCE").strip()])

    def test_computation_chapter(self):
        blocks = chapter_blocks(Path(os.environ["SVRF_MANUAL_ROOT"]), "Effective Property Computation Examples")
        expected = [(1, 1), (2, 2), (6, 8), (1, 1), (2, 2), (2, 2)]
        for i, (src, counts) in enumerate(zip(blocks, expected, strict=True), 1):
            with self.subTest(index=i):
                if i == 6:
                    self.assertIn("...", src)
                    src = src.replace("...", "M PARALLEL", 1)
                tree, _ = self.trees(src)
                self.check(src)
                block = tree.statements[0].property_block
                self.assertEqual((len(block.properties), len(block.body)), counts)
                kinds = ["TOLERANCE"] if i in {2, 4, 5} else []
                kinds.append("EFFECTIVE")
                if i == 6:
                    kinds.append("EFFECTIVE STRING")
                self.assertEqual([c.kind for c in block.controls], kinds)
