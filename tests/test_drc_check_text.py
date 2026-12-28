"""CHECK TEXT mode selection, literal filename ownership and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


DRC, ERC = "DRC CHECK TEXT", "ERC CHECK TEXT"
DUPLICATE = "semantic.results.duplicate"
SYNTAX = "validation.parse_error"


class CheckTextTests(CrossParserChecks):
    def test_exact_heads(self):
        for head in (DRC, ERC):
            for tail in ('"TEXT" ALL', "TEXTS NONE", "TEXT::Out", "TEXT:Name", "TEXT/File",
                         "TEXT-File", "TEXT = COPY 3", "TEXT { COPY 1 }"):
                with self.subTest(head=head, tail=tail):
                    hit = match_tokens(list(Lexer(head.removesuffix("TEXT") + tail).tokens()), 0)
                    self.assertTrue(hit is None or hit[0].name != head)

    def test_modes_and_spans(self):
        for head in (DRC, ERC):
            for modes in ("aLL", "CoMments", "rFi", "nOnE", "aLL rFi", "CoMments rFi"):
                for filename in ("", "MiXeD/Check-02.Out"):
                    with self.subTest(head=head, modes=modes, filename=filename):
                        gap = " /* wrap */\r\n "
                        fields = modes.split() + ([filename] if filename else [])
                        row = gap.join([*head.lower().split(), *fields])
                        src = "  " + row + " // end"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                        self.assertEqual((node.start_offset, node.end_offset), (2, len(row)+2))
                        for arg, raw in zip(node.arguments, fields, strict=True):
                            pos = src.index(raw)
                            self.assertEqual((arg.source_text, arg.start_offset, arg.end_offset),
                                             (raw, pos, pos+len(raw)))
                            if raw == filename:
                                self.assertIsInstance(arg, ast.TraceName)
                                self.assertEqual(arg.name, raw)
                            else:
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (raw.upper(), []))

    def test_literal_filenames(self):
        for head in (DRC, ERC + " ALL"):
            for raw in ('"Two Words.Out"', "'NONE'", '"LAYER"', "rFi/Trace.Out", "COMMENTS-Data",
                        "ALL::Result", "LAYER/Trace", "../Run/Db", "$Root/Db", "$" + "{Root}/Db",
                        "%Root%/Db", "003"):
                with self.subTest(head=head, path=raw):
                    src = head + "\n" + raw
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    name = node.arguments[-1]
                    self.assertEqual((name.source_text, name.start_offset, name.end_offset),
                                     (raw, len(head)+1, len(src)))
                    if raw[0] in "'\"":
                        self.assertIsInstance(name, ast.StringLiteral)
                        self.assertEqual(name.value, raw[1:-1])
                    else:
                        self.assertIsInstance(name, ast.TraceName)
                        self.assertEqual(name.name, raw)

    def test_following_statements(self):
        for row in (DRC + " ALL", ERC + " COMMENTS rFi Out.Txt"):
            for following in ("LAYER Wire 5", "TEXT PRINT ALL", "DRC CHECK MAP Fine ASCII Run.Out",
                              "ERC CHECK TEXT NONE", "COPY 2", "RFI = COPY 2", "ALL::Next = COPY 3",
                              "NONE { COPY 1 }", "RFI AND Metal", "1 AND 2", "(1 AND 2) OR 3",
                              "[PROPERTY\nA = 7\n]"):
                for gap in (" ", " // next\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        left, right = tree.statements
                        self.assertEqual((left.source_text, right.source_text), (row, following))
                        self.assertEqual((left.end_offset, right.start_offset), (len(row), len(row+gap)))

    def test_required_fields(self):
        for head in (DRC, ERC):
            for tail in ("", " LAYER Route 6", "\nLAYOUT DEPTH ALL"):
                self.check(head + tail, "semantic.directive.missing_argument", head)
            self.check(head + ' NONE ""', "semantic.directive.invalid_value", '""')
            self.check(head + ' RFI "open', SYNTAX, '"open')
        self.check(DRC + ' ""', "semantic.directive.invalid_value", '""')
        for field in ("Db.Txt", '"ALL"', "NONE.Txt", "rFi/Path"):
            self.check(ERC + " " + field, SYNTAX, field.split("/")[0])

    def test_option_order_and_recovery(self):
        for head in (DRC, ERC):
            for tail, token in (("ALL Comments", "Comments"), ("COMMENTS ALL", "ALL"),
                                ("NONE rFi", "rFi"), ("rFi NONE", "NONE"), ("RFI rfi", "rfi"),
                                ("RFI ALL", "ALL"), ("COMMENTS RFI RFI", "RFI"),
                                ("ALL Out.Txt\nExtra/DRC", "Extra"), ("ALL Out.Txt NONE", "NONE"),
                                ("NONE [inner = 7]", "[")):
                with self.subTest(head=head, tail=tail):
                    row = head + " " + tail
                    following = "Next::Keep = COPY 4"
                    src = row + " " + following
                    self.check(src, SYNTAX, token)
                    tree, diagnostics = parse_with_diagnostics(src)
                    error, = diagnostics
                    pos = row.rindex(token)
                    self.assertEqual((error.code, error.start_offset, error.end_offset),
                                     ("parser.parse_error", pos, pos+len(token)))
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (row, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        bad, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((bad["type"], offsets(bad)), ("ErrorNode", (0, len(row))))
                        self.assertEqual(offsets(kept), (len(row)+1, len(src)))

    def test_once_per_family_and_configuration(self):
        self.check(DRC + " RFI Db.Txt " + ERC + " ALL Db.Txt")
        for head in (DRC, ERC):
            first, second = head + " ALL Out.Txt", head + " NONE"
            split = "#IFDEF mode\n" + first + "\n#ELSE\n" + second + "\n#ENDIF"
            self.trees(split)
            self.check(split)
            self.check(first + " " + second, DUPLICATE, second, strict=False)
            self.check(split + "\n" + first, DUPLICATE, first, strict=False)
            self.check("#IFDEF mode\n" + first + "\n#ENDIF\n" + second,
                       DUPLICATE, second, strict=False, severity="warning")
