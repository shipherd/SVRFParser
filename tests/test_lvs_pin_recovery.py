"""Pin-list failures own the mappings, not the following SVRF statement."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets


class PinRecoveryTests(CrossParserChecks):
    def check_pin_error(self, marked, token, following="LAYER Keep 7", gap="\n"):
        before, marker, rest = marked.partition("^")
        self.assertTrue(marker and rest.startswith(token))
        bad = before + rest
        src = bad + gap + following
        start, end = len(before), len(before) + len(token)
        line, col = before.count("\n") + 1, len(before.rsplit("\n", 1)[-1]) + 1
        with self.assertRaises(ParseError) as caught:
            parse(src, strict=True)
        exc = caught.exception
        self.assertEqual((exc.line, exc.col, exc.token.raw), (line, col, token))
        self.assertEqual((exc.token.offset, exc.token.end_offset), (start, end))

        tree, warnings = parse_with_diagnostics(src)
        warning, = warnings
        self.assertEqual((warning.code, warning.severity), ("parser.parse_error", "warning"))
        self.assertEqual((warning.line, warning.col, warning.start_offset, warning.end_offset),
                         (line, col, start, end))
        expected, = parse(following, strict=True).statements
        self.assertEqual([type(s) for s in tree.statements], [ast.ErrorNode, type(expected)])
        error, kept = tree.statements
        self.assertEqual((error.start_offset, error.end_offset, error.source_text), (0, len(bad), bad))
        self.assertEqual((kept.start_offset, kept.end_offset, kept.source_text),
                         (len(bad + gap), len(src), following))
        self.assertTrue(kept.structurally_equal(expected))
        self.check_native_recovery(src, tree, start, end)

    def check_native_recovery(self, src, tree, start, end):
        if os.getenv("SVRF_NATIVE_EXE"):
            for flags, rc in ((("--strict",), 1), ((), 0)):
                diag, = json.loads(self.native(src, *flags, "--diagnostics", rc=rc))
                self.assertEqual((diag["code"], diag["start_offset"], diag["end_offset"]),
                                 ("parser.parse_error", start, end))
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
            native = json.loads(self.native(src, "--ast", "--spans"))
            self.assertEqual([(n["type"], offsets(n)) for n in descendants(native)],
                             [(n["type"], offsets(n)) for n in descendants(tree.to_dict())])

    def test_matched_list_keeps_the_inner_error_site(self):
        for tail, token in (
            ("[P=hi^]", "]"),
            ("[P^==hi\n N=lo]", "=="),
            ('[P=hi\r\n N=^3 "extra"="tail"]', "3"),
            ("[P=hi ^[N=lo] Z=end]", "["),
            ("[P=^] [N=next P=other] LAYOUT SOURCE", "]"),
        ):
            with self.subTest(tail=tail):
                self.check_pin_error("LVS DEVICE TYPE R Cell " + tail, token, "Out = COPY Base")

    def test_misplaced_lists(self):
        for tail, token in (
            ("^[P=hi N=lo]", "["),
            ("R\n^[P=hi N=lo]", "["),
            ('^"R" Cell [P=hi N=lo]', '"R"'),
            ("R Cell LAYOUT ^[P=hi N=lo]", "["),
            ("R Cell [P=hi N=lo]\n^[P=other\n N=return]", "["),
            ("R Cell ^2 [P=hi N=lo]", "2"),
            ("R Cell ^(extra) [P=hi N=lo]", "("),
        ):
            with self.subTest(tail=tail):
                self.check_pin_error("LVS DEVICE TYPE " + tail, token)

    def test_unclosed_lists(self):
        for tail, following, gap in (
            ("^[P=hi N=lo", "Out = COPY Base", "\n"),
            ("^[P=hi N=lo", "Out = Base", "\n"),
            ('^[\r\n  "P" = "lead one"\r\n  N=lo', "Out = Base AND Mask", "\r\n"),
            ("^[\nP=hi\nN=lo", "LAYER Keep 7", "\n"),
            ("^[\n  extra=hi\n  other=lo", "Out = Base", "\n"),
            ("^[\n P=1\n N==bad\n G=gate", "LAYER Keep 7", "\n"),
            ("^[P=\nN=lo", "LAYER Keep 7", "\n"),
            ("^[P=hi N=", "Out = COPY Base", "\n"),
            ("^[P=hi N=lo\nSOURCE", 'LAYOUT PATH "demo"', "\n"),
            ("^[P=hi N=lo", "LAYER Keep 7", " "),
            ("^[P=hi N=lo", "LVS DEVICE TYPE R Next [P=top N=bottom]", "\n"),
            ("^[P=hi N=lo", '#IFDEF LIVE\nLAYER Keep 7\n#ENDIF', "\n"),
        ):
            with self.subTest(tail=tail, following=following):
                self.check_pin_error("LVS DEVICE TYPE R Cell " + tail, "[", following, gap)

    def test_following_side_command_is_not_an_option(self):
        self.check_pin_error("LVS DEVICE TYPE R Cell [P^==hi N=lo]", "==", 'LAYOUT PATH "demo"', " ")
        self.check_pin_error("LVS DEVICE TYPE R Cell [P=hi N=lo] ^[P=x N=y]", "[", "SOURCE PRIMARY Top")

    def test_unclosed_at_scope_boundary(self):
        bad = "LVS DEVICE TYPE RESISTOR Unit [POS=hi NEG=lo"
        for prefix, suffix in (
            ("", ""),
            ("DMACRO Fix {\n", "\n}\nLAYER Done 5"),
            ("#IFDEF LIVE\n", "\n#ELSE\nLAYER Save 8\n#ENDIF\nLAYER Done 5"),
        ):
            with self.subTest(prefix=prefix):
                src = prefix + bad + suffix
                start = src.index("[")
                self.check_diagnostics(src, [("validation.parse_error", "error", start, start + 1)])
                tree, warnings = parse_with_diagnostics(src)
                self.assertEqual([(w.code, w.start_offset, w.end_offset) for w in warnings],
                                 [("parser.parse_error", start, start + 1)])
                if prefix:
                    scope, following = tree.statements
                    self.assertEqual((following.name, following.start_offset), ("DONE", src.index("LAYER Done")))
                    if isinstance(scope, ast.IfDef):
                        error, = scope.then_body
                        saved, = scope.else_body
                        self.assertEqual(saved.name, "SAVE")
                    else:
                        self.assertIsInstance(scope, ast.DMacro)
                        error, = scope.body
                else:
                    error, = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.start_offset, error.end_offset, error.source_text),
                                 (len(prefix), len(prefix + bad), bad))
                self.check_native_recovery(src, tree, start, start + 1)

    def test_valid_multiline_pins_and_following_assignment(self):
        src = 'LVS DEVICE TYPE R Cell [\n "P" = "hi lead"\n N=lo\n] SOURCE\nOut = COPY Base'
        tree, _ = self.trees(src)
        device, following = tree.statements
        _, _, pins, side = device.arguments
        self.assertIsInstance(pins, ast.BracketExpr)
        self.assertEqual([item.source_text for item in pins.items], ['"P" = "hi lead"', "N=lo"])
        self.assertEqual([(item.line, item.col) for item in pins.items], [(2, 2), (3, 2)])
        self.assertEqual((side.kind, following.name), ("SOURCE", "OUT"))
