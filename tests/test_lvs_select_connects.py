"""Synthetic LVS connection selectors, layer references, and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEADS = ("LVS RECON SELECT CONNECTS", "LVS SI SELECT CONNECTS")


class LvsSelectConnectsTests(CrossParserChecks):
    def test_modes_and_spans(self):
        for head in HEADS:
            with self.subTest(head=head):
                first = head.lower().replace(" ", "\n ") + " all"
                names = 'FeedA "Feed *" // next\n copy::Arm layer:7 "BY"'
                command = head + " by\n layer " + names
                src = "  " + first + " " + command
                tree, _ = self.trees(src)
                all_node, selected = tree.statements
                self.assertEqual((all_node.source_text, selected.source_text), (first, command))
                for node in tree.statements:
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, head.split())
                mode, = all_node.arguments
                self.assertEqual((mode.kind, mode.arguments, mode.source_text), ("ALL", [], "all"))
                mode, = selected.arguments
                self.assertEqual((mode.kind, mode.source_text), ("BY LAYER", "by\n layer " + names))
                expected = [("FeedA", ast.LayerRef("FEEDA")), ('"Feed *"', ast.StringLiteral("Feed *")),
                            ("copy::Arm", ast.LayerRef("COPY::ARM")), ("layer:7", ast.LayerRef("LAYER:7")),
                            ('"BY"', ast.StringLiteral("BY"))]
                for layer, (text, value) in zip(mode.arguments, expected, strict=True):
                    self.assertTrue(layer.structurally_equal(value))
                    self.assertEqual(layer.source_text, text)

    def test_mixed_connections(self):
        pair = '[by::Pad "Landing site"]'
        triple = '[\n DieA:"under pass"\n  "Die B"::Rail by\n PlugA ]'
        for head in HEADS:
            with self.subTest(head=head):
                selection = "by\n " + pair + triple + "\n[EastA WestA]"
                src = head + " " + selection + " LAYER AfterA 42"
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertEqual(following.name, "AFTERA")
                option, = node.arguments
                self.assertEqual((option.kind, option.source_text), ("BY", selection))
                a, b, c = option.arguments
                self.assertTrue(all(isinstance(group, ast.BracketExpr) for group in option.arguments))
                self.assertEqual([g.source_text for g in option.arguments], [pair, triple, "[EastA WestA]"])
                self.assertEqual((a.items[0].name, a.items[1].value), ("BY::PAD", "Landing site"))
                left, right, via = b.items
                self.assertEqual((left.name, right.name), ("DIEA:under pass", "Die B::RAIL"))
                self.assertEqual((via.kind, via.source_text), ("BY", "by\n PlugA"))
                contact, = via.arguments
                self.assertEqual((contact.name, contact.source_text), ("PLUGA", "PlugA"))
                self.assertEqual([n.name for n in c.items], ["EASTA", "WESTA"])

    def test_concrete_names_and_patterns(self):
        declarations = 'LAYER GridA 11\nLAYER die::GridB 12\nLAYER "Cut set" 13\n'
        src = (HEADS[0] + ' BY LAYER "Top*" GridA\n'
               + HEADS[1] + ' BY [GridA die::GridB BY "Cut set"]\n' + declarations)
        self.trees(src)
        self.check(src)
        for suffix, name in (("BY LAYER GridA other::NetA", "other::NetA"),
                             ('BY [GridA "No rail"]', '"No rail"'),
                             ("BY [GridA die::GridB BY LostA]", "LostA")):
            self.check(declarations + HEADS[1] + " " + suffix, "semantic.reference.undefined", name)
        for suffix in ('BY LAYER ""', 'BY ["" GridA]', 'BY [GridA die::GridB BY ""]'):
            self.check(declarations + HEADS[0] + " " + suffix, "semantic.directive.invalid_value", '""')

    def test_boundaries(self):
        for suffix in ("ALL", 'BY LAYER FeedA\n "Gate*"', "BY\nLAYER FeedA", "BY [FeedA RailA]"):
            command = HEADS[1] + " " + suffix
            for tail in ("NextA = COPY 1", 'blk::NextA = COPY 1', 'BY = COPY 2', '"R1" { COPY 2 }',
                         "COPY 1", "LAYER NextA 3", "1 AND 2", HEADS[0] + " ALL"):
                for gap in (" ", " // break\r\n"):
                    with self.subTest(suffix=suffix, tail=tail, gap=gap):
                        tree, _ = self.trees(command + gap + tail)
                        directive, kept = tree.statements
                        self.assertEqual((directive.source_text, kept.source_text), (command, tail))

    def check_recovery(self, bad, site, gap=" ", tail="NextA = COPY 1"):
        src = bad + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            error, kept = root["statements"]
            self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(bad))))
            self.assertEqual(offsets(kept), (len(bad + gap), len(src)))

    def test_invalid_selectors(self):
        cases = [
            ("", "NextA"), (" LAYERX", "LAYERX"), (" ALL BY LAYER FooA", "BY"),
            (" ALL [FooA BarA]", "["), (" BY", "NextA"), (" BY LAYER", "NextA"),
            (" BY LAYER FooA ALL", "ALL"), (" BY LAYER FooA*", "*"), (" BY LAYER 4", "4"),
            (" BY LAYER FooA [BarA BazA]", "["), (" BY FooA BarA", "FooA"),
            (" BY []", "]"), (" BY [FooA]", "]"), (" BY [FooA BarA BazA]", "BazA"),
            (" BY [FooA BarA BY ]", "]"), (" BY [FooA BarA BY CutA ExtraA]", "ExtraA"),
            (" BY [FooA BarA] BY [BarA BazA]", "BY"), (" BY [FooA + BarA]", "+"),
            (" BY [FooA = 8\n BarA = 9] [X1 X2]", "FooA"), (' BY [FooA "Bar*"]', '"Bar*"'),
            (" BY [FooA (COPY 2)]", "("), (" BY [FooA\n BarA", "NextA"),
        ]
        for suffix, site in cases:
            with self.subTest(suffix=suffix):
                self.check_recovery(HEADS[0] + suffix, site)

    def test_unfinished_continuations(self):
        for suffix, site in ((" BY LAYER bad::", "::"), (" BY [FooA BarA BY bad:", ":"),
                             (" BY [FooA BarA BY", "NextA")):
            self.check_recovery(HEADS[1] + suffix, site, "\n")
        for suffix in (" BY", " BY [FooA BarA BY", " BY [FooA"):
            self.check_recovery(HEADS[1] + suffix, "LAYER", "\n", "LAYER NextA 8")
        for suffix in ("", " BY", " BY LAYER", " BY [FooA BarA"):
            self.check(HEADS[0] + suffix, "validation.parse_error")
        self.check(HEADS[0] + ' BY LAYER "Open*', "validation.parse_error", '"Open*')
