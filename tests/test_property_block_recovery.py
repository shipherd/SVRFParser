"""Property closers must not consume a branch, declaration or macro boundary."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


DEVICE = "LAYER Base 1\nDEVICE R Base Base Base [PROPERTY P\n"
SHARED = "DMACRO Calc {\n#IFDEF FLAG\n[PROPERTY P\n#ELSE\n[PROPERTY Q\n#ENDIF\n"
FOLLOWING = "LAYER After 8"
FIRST = "#IFDEF STYLE 1\n[PROPERTY P\n#ENDIF\n"
SECOND = "#IFDEF STYLE 2\n[PROPERTY P,Q\n#ENDIF\n"
OPTION = "#IFDEF OPTION\nP = 1\n#ENDIF\n"


def wrapper(opener):
    return f"{opener}\nopaque ] [[\n#ENDCRYPT\n"


class PropertyBlockRecoveryTests(CrossParserChecks):
    def statements(self, prefix, boundary=None):
        src = prefix + FOLLOWING
        tree, diagnostics = parse_with_diagnostics(src, strict=not boundary)
        *statements, following = tree.statements
        self.assertIsInstance(following, ast.LayerDef)
        self.assertEqual(following.name, "AFTER")
        self.check(src, "validation.parse_error" if boundary else None, boundary or "")
        want = []
        if boundary:
            start = src.rindex(boundary)
            want = [("parser.property.unterminated", start, start + len(boundary))]
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics], want)
        if os.getenv("SVRF_NATIVE_EXE"):
            flags = [] if boundary else ["--strict"]
            native = json.loads(self.native(src, *flags, "--ast"))
            self.assertEqual(native, json.loads(json.dumps(tree.to_dict(False))))
            ds = json.loads(self.native(src, *flags, "--diagnostics"))
            self.assertEqual([(d["code"], d["start_offset"], d["end_offset"]) for d in ds], want)
        return statements

    def test_device_requires_closer_before_branch_marker(self):
        for marker, tail in (("#ELSE", "#ELSE\nLAYER Other 3\n#ENDIF"), ("#ENDIF", "#ENDIF")):
            for body in ("P = 1\n", wrapper("#ENCRYPT"), ""):
                with self.subTest(marker=marker, body=body):
                    src = "#IFDEF FLAG\n" + DEVICE + body + tail + "\n"
                    conditional, = self.statements(src, marker)
                    device = conditional.then_body[-1]
                    self.assertIsInstance(device, ast.Device)
                    self.assertEqual(len(device.property_specification.body), int(bool(body)))
                    self.assertEqual(len(conditional.else_body), int(marker == "#ELSE"))

    def test_closed_device_in_conditional(self):
        src = "#IFDEF FLAG\n" + DEVICE + "P = 1\n]\n#ELSE\n" + wrapper("#DECRYPT") + "#ENDIF\n"
        conditional, = self.statements(src)
        self.assertIsInstance(conditional.then_body[-1], ast.Device)
        self.assertEqual(conditional.else_body[0].parse_status, "opaque")

    def test_declaration_stays_outside_unclosed_device(self):
        for opener in ("#ENCRYPT", "#DECRYPT"):
            with self.subTest(opener=opener):
                _, device = self.statements(DEVICE + wrapper(opener), "LAYER")
                opaque, = device.property_specification.body
                self.assertEqual(opaque.parse_status, "opaque")

    def test_shared_body_stops_at_macro_closer(self):
        for opener in ("#ENCRYPT", "#DECRYPT"):
            with self.subTest(opener=opener):
                macro, = self.statements(SHARED + wrapper(opener) + "}\n", "}")
                self.assertIsInstance(macro, ast.DMacro)
                conditional, = macro.body
                for arm in (conditional.then_body, conditional.else_body):
                    opaque, = arm[0].body
                    self.assertEqual(opaque.parse_status, "opaque")

    def test_assignment_is_not_a_layer_declaration(self):
        for closer in ("]\n", ""):
            with self.subTest(closer=closer):
                src = DEVICE + wrapper("#ENCRYPT") + "LAYER = 2\n" + closer
                _, device = self.statements(src, None if closer else "LAYER")
                opaque, assignment = device.property_specification.body
                self.assertEqual(opaque.parse_status, "opaque")
                self.assertEqual(assignment.name, "LAYER")

    def test_shared_headers_still_accept_one_closer(self):
        for between in ("", "#IFDEF EXTRA\nP = 1\n#ENDIF\n"):
            with self.subTest(between=between):
                macro, = self.statements(SHARED + between + wrapper("#DECRYPT") + "]\n}\n")
                conditional, = macro.body
                for arm in (conditional.then_body, conditional.else_body):
                    self.assertEqual(arm[0].body[-1].parse_status, "opaque")

    def test_chained_headers_copy_the_program_not_closed_empty_blocks(self):
        for body in ("P = 2\n", OPTION + "P = 2\n", OPTION + "IF (P > 0) P = 2\n"):
            with self.subTest(body=body):
                src = "DMACRO Calc {\n[PROPERTY X ]\n" + FIRST + SECOND + body + "]\n}\n" + FOLLOWING
                tree, _ = self.trees(src)
                macro, following = tree.statements
                empty, first, second = macro.body
                self.assertEqual(empty.body, [])
                self.assertEqual(following.name, "AFTER")
                left, right = first.then_body[0], second.then_body[0]
                self.assertEqual(left.source_text, "[PROPERTY P")
                self.assertEqual(right.source_text, "[PROPERTY P,Q")
                self.assertEqual(len(left.body), 1 + int(body.startswith(OPTION)))
                self.assertEqual(len(right.body), len(left.body))
                for a, b in zip(left.body, right.body, strict=True):
                    self.assertIsNot(a, b)
                    self.assertTrue(a.structurally_equal(b))
                    self.assertEqual(a.start_offset, b.start_offset)

    def test_nested_choices_pass_open_headers_to_outer_program(self):
        src = ("DMACRO Calc {\n#IFNDEF LEGACY\n" + FIRST + "#ELSE\n" + SECOND
               + "#ENDIF\nP = 3\n]\n}\n" + FOLLOWING)
        tree, _ = self.trees(src.replace("\n", "\r\n"))
        choice, = tree.statements[0].body
        for arm in (choice.then_body, choice.else_body):
            assignment, = arm[0].then_body[0].body
            self.assertEqual(assignment.name, "P")

    def test_chained_headers_report_one_missing_closer_before_macro_end(self):
        for body in ("P = 1\n", OPTION + "P = 1\n"):
            with self.subTest(body=body):
                macro, = self.statements("DMACRO Calc {\n" + FIRST + SECOND + body + "}\n", "}")
                self.assertEqual(len(macro.body), 2)
                for choice in macro.body:
                    self.assertEqual(choice.then_body[0].body[-1].name, "P")

    def test_comments_and_strings_do_not_close_a_shared_program(self):
        src = (SHARED + 'P = "]" // ]\n/* [\n ] */ Q = "a\\"],=}///*"\n]\n}\n' + FOLLOWING)
        tree, _ = self.trees(src)
        choice, = tree.statements[0].body
        for arm in (choice.then_body, choice.else_body):
            self.assertEqual([n.name for n in arm[0].body], ["P", "Q"])
