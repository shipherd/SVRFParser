"""Check text and port selection examples from the optional SVRF reference."""

import os
from pathlib import Path
import re
import unittest

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks
from tests.reference_worked import DECKS, VALIDATE, reference_pages


@unittest.skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "external reference not configured")
class ReferenceTextControls(CrossParserChecks):
    @classmethod
    def setUpClass(cls):
        titles = {"TEXT LAYER", "PORT LAYER TEXT", "PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON",
                  "PORT DEPTH", "TEXT DEPTH", "LVS BLACK BOX PORT DEPTH", "ATTACH",
                  "DRC MAP TEXT", "DRC MAP TEXT DEPTH", "DRC MAP TEXT LAYER"}
        cls.pages = dict(reference_pages(Path(os.environ["SVRF_MANUAL_ROOT"]), titles=titles))

    def test_attachment_examples_in_context(self):
        def declarations(names):
            return "".join(f"LAYER {name} {i}\n" for i, name in enumerate(names.split(), 1))

        setups = (
            ("TEXT LAYER", 1, 5, declarations('metal1 metal2 metal3 via1 via2 "port"') + 'CONNECT "port" metal1\n'),
            ("ATTACH", 1, 9, declarations("diffusion poly well metal contact_cut txt")),
            ("PORT LAYER TEXT", 1, 3, declarations("metal1 metal2 via")),
            ("PORT LAYER TEXT", 3, 4, declarations("metal2 wire") + "CONNECT metal2 wire\n"),
            ("PORT DEPTH", 2, 4, declarations("port_txt metal7 metal6") + "CONNECT metal6 metal7\n"),
        )
        self.assertEqual(DECKS["PORT LAYER TEXT"], (1, 3))  # Other blocks are netlist output.
        for topic, index, count, prefix in setups:
            with self.subTest(topic=topic, index=index):
                src = self.pages[topic][index-1]
                tree, _ = self.trees(src)
                self.assertEqual(len(tree.statements), count)
                self.check(prefix + src)
                if topic == "TEXT LAYER":
                    text = tree.statements[0]
                    self.assertEqual([x.value if isinstance(x, ast.NumberLiteral) else x.name for x in text.arguments],
                                     ["METAL1", "METAL2", "METAL3", 50])
                if topic == "ATTACH":
                    first, second = tree.statements[-2:]
                    self.assertEqual((first.layer, first.net, second.layer, second.net), ("TXT", "METAL", "TXT", "POLY"))
                if topic == "PORT DEPTH":
                    variable, depth = tree.statements[:2]
                    self.assertEqual(depth.arguments[0].name, variable.name)

    def test_text_map_depth_and_layer_fields(self):
        for topic, count in (("DRC MAP TEXT", 3), ("DRC MAP TEXT DEPTH", 2), ("DRC MAP TEXT LAYER", 4),
                             ("TEXT DEPTH", 1), ("LVS BLACK BOX PORT DEPTH", 1)):
            self.assertEqual(VALIDATE[topic], tuple(range(1, count+1)))
            for index in VALIDATE[topic]:
                with self.subTest(topic=topic, index=index):
                    src = self.pages[topic][index-1]
                    tree, _ = self.trees(src)
                    self.check(src)
                    if topic == "DRC MAP TEXT LAYER" and index > 2:
                        self.assertIsInstance(tree.statements[0], ast.LayerMap)
                        continue
                    directives = [n for n in tree.statements if isinstance(n, ast.Directive)]
                    match, = [n for n in directives if n.keywords == topic.split() or
                              n.keywords == [*topic.split(), "ALL"]]
                    if topic == "DRC MAP TEXT LAYER":
                        self.assertEqual(len(match.arguments), 3-index)
                        self.assertEqual(match.arguments[-1].source_text, match.source_text.split()[-1])
                    if topic == "DRC MAP TEXT DEPTH":
                        value, = match.arguments
                        if index == 1:
                            self.assertEqual(value.value, 1)
                        else:
                            self.assertEqual(value.name, tree.statements[0].name)
                    if topic == "LVS BLACK BOX PORT DEPTH":
                        self.assertEqual(match.keywords[-1], "ALL")

    def test_ellipsis_fragments_are_not_whole_decks(self):
        for topic in ("PORT LAYER POLYGON", "PORT LAYER MERGED POLYGON", "PORT DEPTH"):
            block = self.pages[topic][0]
            self.assertNotIn(1, DECKS.get(topic, ()))
            parts = re.split(r"(?m)^[ \t]*\.\.\.[ \t]*$", block)
            self.assertGreater(len(parts), 1)
            src, = [s for s in parts if s.strip()]
            tree, _ = self.trees(src)
            if topic == "PORT DEPTH":
                self.assertEqual(tree.statements[0].arguments[0].value, 0)
                self.check("LAYER port_txt 4\nLAYER metal7 1\nLAYER metal6 2\nLAYER via6 3\n" + src)
            else:
                port = tree.statements[3]
                self.assertEqual(port.keywords, topic.split())
                self.assertEqual(port.arguments[0].value, tree.statements[1].name)
                self.check(src + "\nLAYER Extra 1\nCONNECT Extra metal7")
