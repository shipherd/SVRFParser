"""Device extraction examples read from an optional local reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceDeviceLayers(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        root = Path(os.environ["SVRF_MANUAL_ROOT"])
        titles = {"DEVICE LAYER", "LVS ANNOTATE DEVICES", "LVS PUSH DEVICES"}
        cls.pages = dict(reference_pages(root, titles=titles))
        cls.listings = dict(reference_pages(root, titles={"DEVICE LAYER"}, all_pre=True))["DEVICE LAYER"]

    def test_seed_selection_and_template(self):
        self.assertEqual(DECKS["DEVICE LAYER"], (1, 2, 3))
        for i, src in enumerate(self.pages["DEVICE LAYER"], 1):
            with self.subTest(example=i):
                if i == 4:
                    # The printed template listing uses prose lines beginning with '# '.
                    src, count = re.subn(r"(?m)^# ", "// ", src)
                    self.assertEqual(count, 2)
                    prefix = "LAYER ngate 1\nLAYER sd 2\nLAYER bulk 3\nLAYER aux_1 4\n"
                else:
                    prefix = "LAYER PSD 1\n"
                tree, _ = self.trees(src)
                self.check(prefix + src)
                op, = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DEVICE LAYER"]
                if i == 4:
                    self.assertEqual(op.modifiers, ["TEMPLATE", tree.statements[1].template])
                else:
                    self.assertEqual(op.modifiers, ["MP"])

    def test_annotation_use_models(self):
        for i, src in enumerate(self.listings[:4]):
            with self.subTest(listing=i):
                tree, _ = self.trees(src)
                prefix = "LAYER poly 1\nLAYER PSD 2\nLAYER PGATE 3\nLAYER SD 4\nLAYER NW 5\n"
                if i == 3:
                    pin = src.splitlines()[0].split()[-1]
                    prefix += f"LAYER {pin} 6\n"
                self.check(prefix + src)
                op, = [n for n in tree.walk() if isinstance(n, ast.DRCOp) and n.op == "DEVICE LAYER"]
                if i == 3:
                    self.assertEqual(op.modifiers, ["MP", "PROPERTY"])
                else:
                    self.assertEqual(op.modifiers[:2], ["MP", "ANNOTATE"])
                    inputs = [n for n in op.modifiers if isinstance(n, ast.LayerRef)]
                    self.assertEqual(len(inputs), (1, 0, 2)[i])
                    if i:
                        program = op.modifiers[-1]
                        self.assertIsInstance(program, ast.PropertyBlock)
                        self.assertEqual(len(program.properties), i)
                        self.assertEqual(len(program.body), i)

    def test_annotate_and_push_in_context(self):
        annotation = self.pages["LVS ANNOTATE DEVICES"]
        self.assertEqual(DECKS["LVS ANNOTATE DEVICES"], (1, 2, 4))  # Other two blocks are Query Server Tcl.
        prefix = "LAYER PGATE 1\nLAYER SD 2\nLAYER NW 3\nLAYER L1 4\n"
        for i in DECKS["LVS ANNOTATE DEVICES"]:
            with self.subTest(example=i):
                src = annotation[i-1]
                tree, _ = self.trees(src)
                self.check(prefix + src)
                if i == 2:
                    prop, seeds, directive, _ = tree.statements
                    self.assertEqual(seeds.expression.modifiers[-1].name, prop.name)
                    self.assertEqual(directive.arguments[0].name, seeds.name)
                if i == 4:
                    self.assertEqual(tree.statements[0].arguments[0].kind, "SEPARATE PROPERTIES YES")
        self.check(prefix + "\n".join(annotation[i-1] for i in (1, 2, 4)))
        prefix = "LAYER DIFF 1\nLAYER POLY 2\nLAYER METAL 3\nLAYER CONT 4\nLAYER WELL 5\n"
        for i, src in enumerate(self.pages["LVS PUSH DEVICES"], 1):
            with self.subTest(push=i):
                tree, _ = self.trees(src)
                self.check(prefix + ("LAYER SEED 6\nLAYER SD 7\n" if i == 2 else "") + src)
                self.assertIsInstance(tree.statements[-1], ast.Device)
                expected = ["G", "S", "D", "B"] if i == 1 else ["G", "S", "D"]
                self.assertEqual([role for _, role in tree.statements[-1].pins], expected)
