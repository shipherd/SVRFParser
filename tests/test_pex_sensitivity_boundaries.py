"""Ownership of sensitivity fields and neighboring layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX SENSITIVITY "
VAR = HEAD + "VARIATION Film "
OFFSET = VAR + "TYPE MASK_OFFSET_X NAME Side MASK "


class PexSensitivityBoundaries(CrossParserChecks):
    def test_complete_fields_before_operations(self):
        for body in (HEAD + "ON", VAR + "TYPE WIDTH", VAR + "NAME Side", OFFSET + "2",
                     OFFSET + "2 PERCENT +.25", OFFSET + "2 DELTA (-.5)"):
            for following in ("AND 1 2", "NOT INSIDE 1 2", "1 WITH WIDTH < 2", "(1) AREA > 2",
                              "1 COPY", "COPY 1", '1 NET "N"'):
                with self.subTest(body=body, following=following):
                    first, kept = self.trees(body + " " + following)[0].statements
                    self.assertEqual((first.source_text, kept.source_text), (body, following))

    def test_missing_numbers_leave_layer_inputs_intact(self):
        for body in (OFFSET.rstrip(), VAR + "PERCENT", VAR + "DELTA +"):
            for following in ("1 AND 2", "(1) AND 2", "1 AREA > 2", "(1) WITH WIDTH < 2"):
                with self.subTest(body=body, following=following):
                    self.assert_recovery(body, " ", following)

    def test_mask_integrality_before_rounding(self):
        self.check(OFFSET + "(+.02e2) DELTA -.1")
        for field in ("1.000000000000000001", "9007199254740992.5", "+ // wrap\n9999999999999999999e-19"):
            with self.subTest(field=field):
                self.check(OFFSET + "(" + field + ") PERCENT .1", "semantic.directive.invalid_value", field)

    def test_malformed_fields(self):
        for tail, site in (('NAME "Open', '"Open'), ('NAME Scope::"Open', '"Open'),
                           ("TYPE WIDTH::", "WIDTH"), ("TYPE Bad::COPY", "Bad"),
                           ("TYPE (Local = COPY 1)", "("), ("PERCENT (1 AND 2)", "1"),
                           ("DELTA (1 + COPY 2)", "+"), ("DELTA 2::", "::"), ("DELTA 2::COPY", "::")):
            with self.subTest(tail=tail):
                body = VAR + tail
                self.check(body, "validation.parse_error", site)
                self.assert_recovery(body, "\n", "Kept = COPY 3")

    def assert_recovery(self, body, gap, following):
        src = body + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                             [("ErrorNode", (0, len(body))), (type(kept).__name__, (len(body + gap), len(src)))])
