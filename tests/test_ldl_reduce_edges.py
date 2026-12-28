"""Operand boundaries for PERC LDL layout reduction."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


TOP = "PERC LDL LAYOUT REDUCE TOP LAYERS"
CELLS = "PERC LDL LAYOUT REDUCE CELL LIST"


class LdlReduceEdges(CrossParserChecks):
    def test_prefix_and_infix_neighbors(self):
        declarations = "LAYER Ax 31\nLAYER Bx 32\nLAYOUT CELL LIST Omit_8 CoreX\n"
        for row in (CELLS + " Omit_8", TOP + " Ax", TOP + ' Ax "Bx"', TOP + " Ax 32"):
            for operation in ("AND Ax Bx", "AND 31 32", "Ax AND Bx", "Ax AND COPY Bx", "(Ax OR Bx) AND Ax"):
                with self.subTest(row=row, operation=operation):
                    src = declarations + row + " " + operation
                    tree, _ = self.trees(src)
                    self.assertEqual([s.source_text for s in tree.statements[3:]], [row, operation])
                    self.check(src)

    def test_layer_selectors(self):
        row = TOP + ' MASK 0038 "38" layer::"Pair X"'
        following = 'MASK SVDB DIRECTORY "db_x" CCI'
        src = 'LAYER MASK 37\nLAYER "38" 39\nLAYER layer::"Pair X" 40\n' + row + " " + following
        tree, _ = self.trees(src)
        self.check(src)
        node, kept = tree.statements[3:]
        self.assertEqual((node.source_text, kept.source_text), (row, following))
        bare, number, quoted, qualified = node.arguments
        self.assertEqual((bare.name, number.value, quoted.value, qualified.name),
                         ("MASK", 38, "38", "LAYER::Pair X"))

    def test_wrapped_qualified_layer(self):
        field = 'layer // scope\r\n ::"Face X"'
        row = TOP + " 42 " + field
        for following in ("AND 42 43", "42 AND 43", "COPY 42"):
            with self.subTest(following=following):
                src = row + " " + following + '\nLAYER layer::"Face X" 43'
                tree, _ = self.trees(src)
                self.check(src)
                node, kept, _ = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (row, following))
                arg = node.arguments[1]
                self.assertEqual((arg.source_text, arg.name), (field, "LAYER::Face X"))

    def assert_recovery(self, row, token, tail, gap=" "):
        src = row + gap + tail
        start = row.rindex(token)
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(token))])
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                         [("parser.parse_error", start, start + len(token))])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
        if os.getenv("SVRF_NATIVE_EXE"):
            native = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in native["statements"]],
                             [("ErrorNode", (0, len(row))), (type(kept).__name__, (len(row + gap), len(src)))])

    def test_unclosed_quoted_operands(self):
        for head, token in ((TOP + " ", '"Unclosed'), (TOP + " 42 box::", "'Unclosed"), (CELLS + " ", '"Unclosed')):
            with self.subTest(head=head):
                self.assert_recovery(head + token, token, "KeepX = COPY 42", "\r\n")

    def test_bad_selectors(self):
        for suffix, token in (("Stripe?", "Stripe?"), ("deck::Stripe?", "Stripe?"),
                              ("3.5", "3.5"), ("2e2", "2e2"), ("7::ViaX", "7")):
            with self.subTest(suffix=suffix):
                self.assert_recovery(TOP + " 42 " + suffix, token, "LAYER KeepX 41")

    def test_dangling_qualifiers(self):
        for head in (CELLS, TOP):
            for tail in ("KeepX = COPY 42", "KeepX { COPY 42 }", "LAYER KeepX 41"):
                with self.subTest(head=head, tail=tail):
                    self.assert_recovery(head + " ScopeX::", "::", tail)

    def test_bad_operand_before_prefix_operation(self):
        for row, token in ((TOP + " 42 3.5", "3.5"), (TOP + " Stripe?", "Stripe?"),
                           (CELLS + " SetX ExtraX", "ExtraX")):
            with self.subTest(row=row):
                self.assert_recovery(row, token, "AND 41 42")

    def test_reject_whole_parenthesized_field(self):
        for head in (CELLS, TOP + " 42"):
            for bad in ("(COPY 41)", "(InnerX = COPY 41)"):
                with self.subTest(head=head, bad=bad):
                    self.assert_recovery(head + " " + bad, "(", "LAYER KeepX 43")
