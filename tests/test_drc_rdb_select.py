"""Operation and rule selectors, statement boundaries and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEADS = ("DRC SELECT RDB", "DRC UNSELECT RDB")


class DrcRdbSelectTests(CrossParserChecks):
    def test_exact_heads(self):
        for head in HEADS:
            prefix = head.removesuffix("RDB")
            for tail in ('"RDB" DEN Pick', "RDBs DEN Pick", "RDB::Pick", "RDB:Sub",
                         "RDB = COPY 3", "RDB { COPY 3 }", "RDB-Name"):
                with self.subTest(head=head, tail=tail):
                    hit = match_tokens(list(Lexer(prefix + tail).tokens()), 0)
                    self.assertTrue(hit is None or hit[0].name != head)

    def test_fields_and_spans(self):
        operations = ("dEn", "nAR", "DfmRdb")
        names = ('"Mixed Group"', "DFMRDB::Fine", "NAR?AND", "Gate-B/Path", "003.2:1.5V", '"DEN"', '"LAYER"')
        for head in HEADS:
            for gap in (" ", " /* wrap */\r\n "):
                with self.subTest(head=head, gap=gap):
                    row = gap.join((*head.lower().split(), *operations, *names))
                    src = "  " + row + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(row)))
                    for j, (arg, raw) in enumerate(zip(node.arguments, operations + names, strict=True)):
                        start = src.index(raw)
                        self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset),
                                         (raw, start, start + len(raw)))
                        if j < len(operations):
                            self.assertIsInstance(arg, ast.GeometryOption)
                            self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))
                        else:
                            self.assertIsInstance(arg, ast.StringLiteral)
                            self.assertEqual(arg.value, raw.strip('"'))

    def test_prefixed_output_is_not_a_qualified_layer(self):
        for head in HEADS:
            row = head + " NAR Pick"
            src = "Notice: " + row
            self.check(src, "validation.parse_error", ":")
            tree, diagnostics = parse_with_diagnostics(src)
            self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
            error, kept = tree.statements
            self.assertIsInstance(error, ast.ErrorNode)
            self.assertEqual((error.source_text, kept.source_text), ("Notice:", row))
            self.assertEqual(kept.keywords, head.split())
        self.trees("Notice:DRC = COPY 2")

    def test_repeated_and_opposite_selections(self):
        rows = [head + " " + op + " Fine Coarse" for op in ("NAR", "DFMRDB", "DEN") for head in HEADS]
        for gap in (" ", "\n"):
            src = gap.join(rows)
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], rows)
            self.check(src)

    def test_following_statements(self):
        for head in HEADS:
            for following in ("NAR = COPY 4", "DEN::Keep = COPY 3", 'DFMRDB { COPY 5 }',
                              "LAYER Wire 10", "DRC SELECT CHECK Fine", "A AND B", "(1 AND 2) AND 3"):
                for gap in (" ", " // next\n"):
                    with self.subTest(head=head, following=following, gap=gap):
                        row = head + " NAR Pick"
                        tree, _ = self.trees(row + gap + following)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row+gap)))

    def test_required_fields_and_order(self):
        for head in HEADS:
            for tail in ("", " DEN", " NAR DFMRDB"):
                row = head + tail
                self.check(row, "semantic.directive.missing_argument", row)
                self.check(row + " LAYER Wire 3", "semantic.directive.missing_argument", row)
            self.check(head + ' NAR ""', "semantic.rule_selection.empty_name", '""')
            self.check(head + " DEN Fine\nnAr Other", "semantic.rule_selection.option_order", "nAr")
            self.check(head + ' DEN "open', "validation.parse_error", '"open')

    def test_bad_field_and_recovery(self):
        for head in HEADS:
            for tail, token in ((" DenX Fine", "DenX"), (' "DEN" Fine', '"DEN"'), (" DEN::Fine", "DEN"),
                                (" DEN Fine,\nOther", ","), (" DEN [inner = 2]", "[")):
                for gap, following in ((" ", "Next::Keep = COPY 4"), ("\n", "LAYER Wire 1"),
                                       (" ", "DRC UNSELECT RDB NAR Fine")):
                    with self.subTest(head=head, tail=tail, following=following):
                        row = head + tail
                        src = row + gap + following
                        start = row.index(token)
                        self.check_diagnostics(src, [("validation.parse_error", "error", start, start + len(token))])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, = diagnostics
                        self.assertEqual((error.code, error.start_offset, error.end_offset),
                                         ("parser.parse_error", start, start + len(token)))
                        bad, kept = tree.statements
                        self.assertIsInstance(bad, ast.ErrorNode)
                        self.assertEqual((bad.source_text, kept.source_text), (row, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            bad, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((bad["type"], offsets(bad)), ("ErrorNode", (0, len(row))))
                            self.assertEqual(offsets(kept), (len(row+gap), len(src)))
