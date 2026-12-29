"""Distinguish incomplete bracket expressions from opaque bracket contents."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class IncompleteBrackets(CrossParserChecks):
    def test_premature_closing_delimiter(self):
        for src, token in (
            ("[AREA(MaskQ) / (COUNT(MaskQ)] < LimitQ", "]"),
            ("ResultQ = [1 / (2] < 4", "]"),
            ("CheckQ { [1 + ] < 4 }", "]"),
            ("ResultQ = [1 +\r\n ]", "]"),
            ("ResultQ = [[1 + ] + 2]", "]"),
            ("ResultQ = [1 + (2 / )]", ")"),
            ("ResultQ = [1 + 2)]", ")"),
        ):
            with self.subTest(src=src):
                i = src.index(token)
                self.check_diagnostics(src, [("validation.parse_error", "error", i, i + 1)])

    def test_missing_close(self):
        for src in ("ResultQ = [1 + 2", "ResultQ = [1 +", "ResultQ = [[1 + 2]"):
            with self.subTest(src=src):
                self.check(src, "validation.parse_error", "")

    def test_recovery_preserves_next_assignment(self):
        following = "NextQ = COPY 1"
        for broken in ("BadQ = [1 +", "BadQ = [1 / (2] < 4", "BadQ = [[1 + ] + 2]"):
            with self.subTest(broken=broken):
                src = broken + "\n" + following
                tree, warnings = parse_with_diagnostics(src)
                self.assertEqual(len(warnings), 1)
                roots = [tree.to_dict()]
                if os.getenv("SVRF_NATIVE_EXE"):
                    roots.append(json.loads(self.native(src, "--ast", "--spans")))
                for root in roots:
                    bad, kept = root["statements"]
                    self.assertEqual(bad["type"], "ErrorNode")
                    self.assertEqual(offsets(bad), (0, len(broken)))
                    self.assertEqual((kept["type"], kept["name"]), ("LayerAssignment", "NEXTQ"))
                    self.assertEqual(offsets(kept), (src.index(following), len(src)))

    def test_recovery_inside_rule(self):
        src = "CheckQ { BadQ = [1 / (2] < 3\nCOPY 1 }"
        tree, warnings = parse_with_diagnostics(src)
        self.assertEqual(len(warnings), 1)
        roots = [tree.to_dict()]
        if os.getenv("SVRF_NATIVE_EXE"):
            roots.append(json.loads(self.native(src, "--ast", "--spans")))
        for root in roots:
            rule, = root["statements"]
            bad, kept = rule["body"]
            self.assertEqual(bad["type"], "ErrorNode")
            self.assertEqual(kept["op"], "COPY")
            self.assertEqual(offsets(kept), (src.index("COPY"), src.index(" }")))

    def test_valid_expressions_and_properties(self):
        for src in (
            "ResultQ = [1 /\n(2)] < 4",
            'LAYER "MaskQ" 1\nResultQ = ["MaskQ"]',
            'LAYER "[1/(2]" 1\nResultQ = "[1/(2]"',
            "ResultQ = DFM PROPERTY 1 [ScoreQ = AREA()]",
            "LAYER MetalQ 1\nResultQ = DFM PROPERTY MetalQ [- = AREA(MetalQ)] > 0",
        ):
            with self.subTest(src=src):
                self.check(src)
                self.trees(src)
        self.check('ResultQ = "[1/(2]"', "semantic.reference.undefined", '"[1/(2]"')

    def test_opaque_fallback(self):
        for body in ("[NameQ StepQ *]", '[NameQ "(" "]"]',
                     "[ScoreQ = (COUNT(MaskQ) == 0) ? 0 :\n#IFDEF CondQ\n1\n#ELSE\n2\n#ENDIF\n]"):
            with self.subTest(body=body):
                src = "ResultQ = " + body
                node = parse(src, strict=True).statements[0].expression
                self.assertIsInstance(node, ast.StringLiteral)
                self.assertEqual(node.source_text, body)
                if os.getenv("SVRF_NATIVE_EXE"):
                    root = json.loads(self.native(src, "--strict", "--ast"))
                    self.assertEqual(root["statements"][0]["expression"], node.to_dict(False))
