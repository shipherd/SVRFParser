"""Four-sided enclosure rules and their expression boundaries."""

import itertools
import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER A 1\nLAYER B 2\n"
HEAD = "RECTANGLE ENCLOSURE "


class RectangleEnclosureTests(CrossParserChecks):
    def test_order_and_original_ranges(self):
        src = (LAYERS + "VARIABLE X 2\nVARIABLE Y 3\n"
               "R { RECTANGLE ENCLOSURE (A OR B) B ABUT >= 0 < 90 SINGULAR\n"
               "OUTSIDE ALSO STRADDLING ORTHOGONAL ONLY\n"
               "BAD 0 (X + Y) OPPOSITE 2 SQUARE 3 OPPOSITE EXTENDED (2 * X)\n"
               "GOOD 1 2 3 4 }")
        tree, _ = self.trees(src)
        self.check(src)
        op, = tree.statements[-1].body
        self.assertEqual([x.source_text for x in op.operands], ["(A OR B)", "B"])
        self.assertEqual([f.kind for f in op.modifiers],
                         ["ABUT", "SINGULAR", "OUTSIDE ALSO STRADDLING", "ORTHOGONAL ONLY", "BAD", "GOOD"])
        self.assertEqual([c.source_text for c in op.modifiers[0].arguments], [">= 0", "< 90"])
        sides = op.modifiers[4].arguments
        self.assertTrue(all(isinstance(x, ast.EnclosureSide) for x in sides))
        self.assertEqual([x.spacing.source_text for x in sides], ["0", "(X + Y)", "2", "3"])
        self.assertEqual([x.metric and x.metric.source_text for x in sides],
                         [None, "OPPOSITE", "SQUARE", "OPPOSITE EXTENDED (2 * X)"])
        self.assertEqual(sides[3].source_text, "3 OPPOSITE EXTENDED (2 * X)")
        self.assertEqual(sides[3].metric.arguments[0].source_text, "(2 * X)")

    def test_all_side_metric_positions(self):
        metrics = ("", " OPPOSITE", " SQUARE", " OPPOSITE EXTENDED 9")
        combinations = list(itertools.product(metrics, repeat=4))
        rules = ["GOOD " + " ".join(str(i) + m for i, m in enumerate(row, 1)) for row in combinations]
        source = LAYERS + "R { " + HEAD + "A B ABUT\n" + "\n".join(rules) + "\n}"
        tree, _ = self.trees(source)
        self.check(source)
        abut, *fields = tree.statements[-1].body[0].modifiers
        self.assertEqual((abut.kind, abut.arguments), ("ABUT", []))
        for row, f in zip(combinations, fields, strict=True):
            self.assertEqual([x.spacing.value for x in f.arguments], [1, 2, 3, 4])
            self.assertEqual([x.metric.source_text if x.metric else "" for x in f.arguments],
                             [m.strip() for m in row])

    def test_boundaries_and_variable_roles(self):
        src = (LAYERS + "DMACRO EncloseWith X Y {\n"
               "Z = RECTANGLE ENCLOSURE A B\nGOOD 1 (X+Y) OPPOSITE 1 (X+Y) OPPOSITE\n"
               "OUTSIDE ALSO BAD X Y X Y\nCOPY Z\n}\n")
        self.trees(src)
        self.check(src)
        expr = HEAD + "A B GOOD 1 2 3 4"
        src = LAYERS + "R { " + expr + " OUTSIDE A\nGOOD = COPY A\nBAD::Q = COPY B\nCOPY GOOD\n}"
        tree, _ = self.trees(src)
        join, good, bad, _ = tree.statements[-1].body
        self.assertEqual((join.op, good.name, bad.name), ("OUTSIDE", "GOOD", "BAD::Q"))
        self.check(src)
        for arg in ("Missing", "2 OPPOSITE EXTENDED Missing"):
            self.check(LAYERS + "R { " + HEAD + "A B GOOD 1 2 3 " + arg + " }",
                       "semantic.reference.scalar_undefined", "Missing")
        rule = "R { " + HEAD + "A B GOOD Gap 1 Gap 1 OPPOSITE EXTENDED Gap }"
        decl = "VARIABLE Gap 2\n"
        late = LAYERS + rule + "\n" + decl
        self.check_diagnostics(late, [
            ("semantic.variable.before_definition", "error", i, i + 3)
            for i in range(len(LAYERS + rule)) if late.startswith("Gap", i)
        ])
        self.check(LAYERS + decl + rule)

    def test_known_values_and_polygon_requirements(self):
        for body, code, token in (
            ("A B GOOD 1 Zero SQUARE 1 2", "spacing", "Zero"),
            ("A B BAD 1 0 OPPOSITE 1 2", "spacing", "0"),
            ("A B BAD (0-1) 3 2 3", "spacing", "(0-1)"),
            ("A B GOOD 1 2 3 4 OPPOSITE EXTENDED Zero", "extension", "Zero"),
            ("A B ABUT < 180 GOOD 0 1 0 1", "angle", "< 180"),
            ("A B ABUT > (-1) GOOD 0 1 0 1", "angle", "> (-1)"),
            ("A B ABUT >= 90 < 90 GOOD 1 2 3 4", "interval", "< 90"),
            ("A B ABUT >= 0 >= 90 GOOD 1 2 3 4", "interval", ">= 90"),
            ("(ANGLE A == 45) B GOOD 1 2 3 4", "layer_kind", "(ANGLE A == 45)"),
            ("A (EXT A < 4) BAD 1 2 3 4", "layer_kind", "(EXT A < 4)"),
        ):
            with self.subTest(body=body):
                self.check(LAYERS + "VARIABLE Zero 0\nR { " + HEAD + body + " }",
                           "semantic.rectangle_enclosure." + code, token)
        self.check(LAYERS + "R { " + HEAD + "A B ABUT == 0 BAD 0 0 0 0 }")

    def test_missing_or_extra_fields_preserve_next_definition(self):
        for bad in (
            "A B", "A B ABUT<90 SINGULAR", "A GOOD 1 2 3 4", "A B GOOD 1 2 3",
            "A B ABUT<90 SINGULAR OUTSIDE ALSO GOOD 0.1 0.2 OPPOSITE",
            "A B GOOD 1 2 3 BAD 1 2 3 4", "A B GOOD 1 2 3 4 5", "A B GOOD 1 2 3 4 BAD",
            "A B BAD 1 2 3 4 OPPOSITE EXTENDED", "A B BAD 1 2 3 4 SQUARE OPPOSITE",
            "A B ABUT ABUT GOOD 1 2 3 4", "A B BAD 1 2 3 4 STRADDLING", "A B OUTSIDE GOOD 1 2 3 4",
            "A B ORTHOGONAL GOOD 1 2 3 4", "A B GOOD 1 2 3 4 5 SQUARE",
        ):
            with self.subTest(bad=bad):
                src = "X = " + HEAD + bad + "\nNextLayer = COPY B"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                first, next_layer = tree.statements
                self.assertIsInstance(first, ast.ErrorNode)
                self.assertEqual(next_layer.name, "NEXTLAYER")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
