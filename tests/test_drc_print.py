"""Layer operands, reference checks and boundaries of DRC PRINT measurements."""

import json
import os

from svrf_parser import ast, drc_print, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEADS = ("DRC PRINT AREA", "DRC PRINT EXTENT", "DRC PRINT PERIMETER")
DEFINES = "DRC PRINT DEFINES"
KIND = "semantic.drc_print.layer_kind"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class DrcPrintTests(CrossParserChecks):
    def test_exact_heads(self):
        self.assertEqual(drc_print.HEADS, {tuple(h.split()) for h in HEADS})
        for head in HEADS:
            hit = match_tokens(list(Lexer(head.lower() + " 1").tokens()), 0)
            self.assertEqual((hit[0].name, hit[1]), (head, 3))
            for suffix in ("2", "::Cell", ":7", "-X", "/Run", "\\Dir", "*", " = COPY 2", "\n{ COPY 1 }"):
                with self.subTest(head=head, suffix=suffix):
                    tokens = list(Lexer(head + suffix, recover_invalid=suffix.startswith("\\")).tokens())
                    hit = match_tokens(tokens, 0)
                    self.assertTrue(hit is None or hit[0].name not in HEADS)
            quoted = 'DRC PRINT "' + head.split()[-1] + '" 1'
            self.assertIsNone(match_tokens(list(Lexer(quoted).tokens()), 0))

    def test_wrapped_layers_and_spelling(self):
        declarations = 'LAYER mIxEd 2\nLAYER Drc::"LoW" 5\nLAYER "Map/Run A" 7\n'
        raw = ("mIxEd", 'Drc::"LoW"', '"Map/Run A"', "009")
        gap = " // wrap\r\n  "
        for head in HEADS:
            with self.subTest(head=head):
                prefix = gap.join(head.lower().split())
                row = gap.join((prefix, *raw))
                src = declarations + row + " // done"
                tree, _ = self.trees(src)
                self.check(src)
                node = tree.statements[-1]
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                self.assertEqual((node.start_offset, node.end_offset), (len(declarations), len(declarations + row)))
                self.assertEqual(list(drc_print.fields(node)), [("layer", x) for x in node.arguments])
                cursor = len(declarations + prefix)
                for arg, token in zip(node.arguments, raw, strict=True):
                    start = cursor + len(gap)
                    cursor = start + len(token)
                    self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset), (token, start, cursor))
                first, qualified, quoted, number = node.arguments
                self.assertEqual([type(x) for x in node.arguments],
                                 [ast.LayerRef, ast.LayerRef, ast.StringLiteral, ast.NumberLiteral])
                self.assertEqual((first.name, qualified.name, quoted.value, number.value),
                                 ("MIXED", "DRC::LoW", "Map/Run A", 9))
                self.assertIn(head + ' mIxEd Drc::"LoW" "Map/Run A" 9', SvrfPrinter().emit(tree))

    def test_layer_kinds_and_repetition(self):
        prelude = "LAYER Film 6\nRegionA = COPY Film\n"
        src = prelude + "\n".join(h + " Film RegionA 0 1048575 Film" for h in HEADS * 2)
        tree, _ = self.trees(src)
        self.assertEqual([len(n.arguments) for n in tree.statements[2:]], [5] * 6)
        self.check(src)
        edge = "LineA = DFM EMPTY 2\n"
        self.check(edge + HEADS[0] + " 3 LineA 2", KIND, "LineA")
        self.check(edge + HEADS[1] + " LineA\n" + HEADS[2] + " LineA")
        for head in HEADS:
            self.check("Marks = DFM EMPTY 3\n" + head + " Marks", KIND, "Marks")
            for raw in ("1.25", "1048576"):
                self.check(head + " 2 " + raw, KIND, raw)
            self.check(head + ' ""', "semantic.directive.invalid_value", '""')
            for raw in ("NotDeclared", "Print::Unknown", '"Other/Name"'):
                self.check(head + " 2 " + raw + " 3", "semantic.reference.undefined", raw)
        conditional = "#IFDEF ON\nLAYER Selected 7\n"
        self.check(conditional + HEADS[0] + " Selected\n#ENDIF")
        self.check(conditional + "#ENDIF\n" + HEADS[0] + " Selected", "semantic.reference.conditional", "Selected")

    def test_defines_remains_a_closed_directive(self):
        for gap in (" ", "\n"):
            for mode in ("YES", "NO"):
                rows = (HEADS[0] + " 3", DEFINES + " " + mode, HEADS[1] + " 4", HEADS[2] + " 5")
                src = gap.join(rows)
                tree, _ = self.trees(src)
                self.check(src)
                self.assertEqual([x.source_text for x in tree.statements], list(rows))
                switch = tree.statements[1]
                self.assertEqual((switch.keywords, switch.arguments), (DEFINES.split(), [mode]))
            self.check(gap.join((HEADS[0] + " 1", DEFINES, HEADS[1] + " 2")), MISSING, DEFINES)
            self.check(HEADS[2] + " 1" + gap + DEFINES + " Maybe", "semantic.directive.invalid_value", DEFINES + " Maybe")

    def test_adjacent_statements(self):
        row = HEADS[0] + " 7 8"
        for tail in ("Print::X = COPY 1", "CellRC { COPY 3 }", "LAYER Next 4", "1 AND 2", "(1) AND 2",
                     "AND 1 2", "INSIDE EDGE 1 2", "1 INSIDE EDGE 2", "1 NOT INSIDE 2",
                     "COPY 2", "AREA 1 > 0", "EXTENT 3", "PERIMETER 1 > 3", 'DRC RESULTS DATABASE "Case.X"'):
            for gap in (" ", "\n"):
                with self.subTest(gap=gap, tail=tail):
                    src = row + gap + tail
                    tree, _ = self.trees(src)
                    self.check(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, second.source_text), (row, tail))
                    self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))
                    self.assertEqual([arg.value for arg in first.arguments], [7, 8])

    def test_missing_layers(self):
        for head in HEADS:
            self.check(head, MISSING, head)
            for tail in (DEFINES + " YES", "LAYER Kept 2", "Next = COPY 3", "RC { COPY 4 }", "1 AND 2"):
                with self.subTest(head=head, tail=tail):
                    src = head + " " + tail
                    tree, _ = self.trees(src)
                    first, second = tree.statements
                    self.assertEqual((first.source_text, first.arguments, second.source_text), (head, [], tail))
                    self.check(src, MISSING, head)

    def test_bad_operands_and_recovery(self):
        for bad, site in (("2 + 3", "+"), ("-1", "-"), ("(2)", "("), ("$other", "$"), ('"Open', '"Open')):
            self.check(HEADS[1] + " " + bad, SYNTAX, site)
        for bad, site in (("1, 2", ","), ("Broken::", "::"), ("1 [ tmp = COPY 2 ]", "[")):
            row = HEADS[2] + " " + bad
            start = row.index(site)
            span = (start, start + len(site))
            for tail in (DEFINES + " NO", "LAYER Kept 4", "Other = COPY 2", "1 AND 2"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, gap=gap, tail=tail):
                        src = row + gap + tail
                        self.check_diagnostics(src, [(SYNTAX, "error", *span)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        diagnostic, = diagnostics
                        self.assertEqual((diagnostic.code, diagnostic.start_offset, diagnostic.end_offset),
                                         ("parser.parse_error", *span))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(row))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(row + gap), len(src))))
