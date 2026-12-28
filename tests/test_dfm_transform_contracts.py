import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class TransformContracts(CrossParserChecks):
    def rejected(self, tail, site):
        broken = "X = DFM TRANSFORM " + tail
        src = broken + "\nFLIPX = 1"
        at = broken.index(site)
        self.check_diagnostics(src, [("validation.parse_error", "error", at, at + len(site))])
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        error, following = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, following.name), (broken, "FLIPX"))
        if os.getenv("SVRF_NATIVE_EXE"):
            root = json.loads(self.native(src, "--ast", "--spans"))
            error, following = root["statements"]
            self.assertEqual((error["type"], offsets(error), following["name"]),
                             ("ErrorNode", (0, len(broken)), "FLIPX"))

    def test_layer_operands(self):
        for prefix in ("", "1 INPLACE CLUSTER "):
            for value in ('""', "1.5", "1048576", "(-1)", "(1 + 2)"):
                with self.subTest(prefix=prefix, value=value):
                    self.rejected(prefix + value, "(" if value.startswith("(") else value)

    def test_numeric_fields_reject_nested_layer_operations_and_constraints(self):
        for tail in ("ROTATION (1 OR 2)", "ROTATION 0 CENTER (1 > 0) 2",
                     "ROTATION 0 CENTER 2 (1 AND 2)", "FLIPX (1 + (2 OR 3))",
                     "FLIPY (1 + \"v\")"):
            with self.subTest(tail=tail):
                self.rejected("1 " + tail, "(")

    def test_wrapped_recovery(self):
        for tail, site in (("1 FLIPX\n3 +\nFLIPY 2\nINPLACE", "3"),
                           ("1 ROTATION (1 + )\nFLIPY 2\nINPLACE", ")"),
                           ("1 FLIPX ()\nFLIPY 2", ")"),
                           ("1 INPLACE\nCLUSTER\n-1", "-"),
                           ("1 ROTATION 0 CENTER 2 3 4\nFLIPY 2", "4"),
                           ("1 FLIPX 2\nROTATION 0\nCENTER 2 3\nFLIPY 1", "ROTATION")):
            with self.subTest(tail=tail):
                self.rejected(tail, site)

    def test_polygon_roles_and_order(self):
        prefix = "LAYER A 1\nLAYER B 2\nE = ANGLE A == 0\n"
        self.check(prefix + "X = DFM TRANSFORM E", "semantic.dfm_geometry.layer_kind", "E")
        src = prefix + "X = DFM TRANSFORM (A OR B) ROTATION (1+2)\nFLIPY -1\nINPLACE CLUSTER 2"
        self.check(src)
        tree, _ = self.trees(src)
        op = tree.statements[-1].expression
        self.assertEqual([m.kind for m in op.modifiers], ["ROTATION", "FLIPY", "INPLACE"])
        cluster, = op.modifiers[-1].arguments
        self.assertEqual((cluster.kind, cluster.arguments[0].value), ("CLUSTER", 2))
