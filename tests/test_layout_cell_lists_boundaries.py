"""Cell list literals and ownership of the following statement."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


HEAD = "LAYOUT CELL LIST "
LAYERS = "LAYER TagA 1\nLAYER TagB 2\nLAYER NS::TagC 3\nLAYER TEXTED 4\n"


class LayoutCellListBoundaries(CrossParserChecks):
    def test_patterns_and_keyword_references(self):
        src = (HEAD + 'By "A*"\n' + HEAD + 'Texted "*B"\n'
               + HEAD + 'GroupA "&bY" "!&TeXted" "TEXTED" "!BY*" TEXTED LVS_BOX_BLACK\n'
               'LAYOUT PRESERVE CELL LIST BY\nPEX PRESERVE CELL LIST Texted')
        tree, _ = self.trees(src)
        self.check(src)
        fields = tree.statements[2].arguments
        self.assertEqual([a.value for a in fields[1:5]], ["&bY", "!&TeXted", "TEXTED", "!BY*"])
        self.assertEqual([a.kind for a in fields[5:]], ["TEXTED", "LVS_BOX_BLACK"])
        self.check(HEAD + 'GroupA "*" "!&TEXTED"', "semantic.cell_list.unknown_cell_list", '"!&TEXTED"')
        self.check(HEAD + 'GroupA "&By*"', "semantic.cell_list.list_reference", '"&By*"')

    def test_wrapped_name_and_qualified_layers(self):
        for gap in (" ", " // wrap\r\n "):
            row = HEAD + gap + 'GroupA BY LAYER "BY"::"Tag x" TEXTED::TagB TEXTED'
            src = 'LAYER "BY"::"Tag x" 3\nLAYER TEXTED::TagB 4\n' + row
            tree, _ = self.trees(src)
            self.check(src)
            name, selector, flag = tree.statements[-1].arguments
            self.assertEqual((name.name, selector.kind, flag.kind), ("GroupA", "BY LAYER", "TEXTED"))
            self.assertEqual([a.name for a in selector.arguments], ["BY::Tag x", "TEXTED::TAGB"])

    def test_following_operations(self):
        prefix = LAYERS + HEAD + 'Seed "X*"\n'
        for row, following in (
            (HEAD + 'GroupA "*"', "TagA AND TagB"),
            (HEAD + 'GroupA "&Seed" "!X*"', '"TagA" OR TagB'),
            (HEAD + 'GroupA "*" TEXTED', "NS::TagC XOR TagB"),
            (HEAD + 'GroupA BY LAYER TagA', "TEXTED AND TagB"),
            (HEAD + 'GroupA BY LAYER TagA LVS_BOX_REGULAR', "TagB AREA > 3"),
            (HEAD + 'GroupA "*"', "TagA COPY"),
            (HEAD + 'GroupA "X*" TEXTED', "TagA SIZE BY 3"),
            (HEAD + 'GroupA BY LAYER TagA', "TagB WITH WIDTH > 2"),
            (HEAD + 'GroupA "*"', 'TagA NET "Pin"'),
            ("LAYOUT PRESERVE CELL LIST Seed", "TagA AND TagB"),
            ("PEX PRESERVE CELL LIST Seed", "1 XOR TagB"),
            (HEAD + 'GroupA "*"', "AND TagA TagB"),
            (HEAD + 'GroupA\nLeaf', "COPY TagB"),
            (HEAD + 'GroupA BY LAYER\nTagA', "AND TagA TagB"),
        ):
            for gap in (" ", " // next\r\n "):
                with self.subTest(row=row, following=following, gap=gap):
                    src = prefix + row + gap + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements[5:]
                    self.assertEqual((first.source_text, second.source_text), (row, following))

    def test_malformed_fields_keep_next_statement(self):
        for bad, site, tail in (
            (HEAD + 'GroupA "Leaf*', '"Leaf*', "LAYOUT SYSTEM GDSII"),
            (HEAD + 'GroupA "!&By', '"!&By', "LAYER TagA 1"),
            ('PEX PRESERVE CELL LIST "Seed', '"Seed', "LAYER TagA 1"),
            (HEAD + "GroupA BY LAYER TagA::", "::", "LAYOUT SYSTEM GDSII"),
            (HEAD + "GroupA BY LAYER $", "$", "LAYER TagA 1"),
            (HEAD + "GroupA BY LAYER 7", "7", "LAYER TagA 1"),
            (HEAD + "GroupA BY LAYER !Skip", "!", "LAYER TagA 1"),
            (HEAD + "GroupA", "TagA", "TagA AND TagB"),
            (HEAD + "GroupA BY LAYER", "TagA", "TagA AND TagB"),
            (HEAD + "GroupA Leaf*", "Leaf", "TagA AND TagB"),
        ):
            for gap in (("\n",) if '"' in bad else (" ", "\n")):
                with self.subTest(bad=bad, gap=gap):
                    src = bad + gap + tail
                    tree, issues = parse_with_diagnostics(src)
                    issue, = issues
                    self.assertEqual((issue.start_offset, issue.end_offset),
                                     (src.index(site), src.index(site) + len(site)))
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
