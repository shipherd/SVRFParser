"""Variation table ownership, expression roles and recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PARASITIC VARIATION"
PREFIX = "LAYER Rail 51\nRESISTANCE SHEET rail [4 5]\n"
ROW = "SPACE <= 7 DRAWN_WIDTH > 2 VALUE 4"
MODEL = "semantic.pex.variation_model"
INVALID = "semantic.directive.invalid_value"
INTERVAL = "semantic.pex.variation_interval"
SYNTAX = "validation.parse_error"


class ParasiticVariationTests(CrossParserChecks):
    def test_table_fields_and_spans(self):
        for key in ("Width", "Sheet", "Rho"):
            for left, right in (("", ""), ("{\n", "\n}")):
                with self.subTest(key=key, braced=bool(left)):
                    body = (key + "\n" + left + ROW + "\nspace >\n7 <= 12.25\n"
                            "Drawn_Width >= 1 < 3.5 value .08" + right)
                    src = PREFIX + "parasitic // continued\r\nVariation Rail " + body
                    self.check(src)
                    tree, _ = self.trees(src)
                    node = tree.statements[-1]
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (len(PREFIX), len(src)))
                    layer, prop = node.arguments
                    self.assertIsInstance(layer, ast.LayerRef)
                    self.assertEqual((layer.name, layer.source_text), ("RAIL", "Rail"))
                    self.assertIsInstance(prop, ast.GeometryOption)
                    self.assertEqual((prop.kind, prop.source_text), (key.upper(), body))
                    self.assertEqual([f.kind for f in prop.arguments], ["SPACE", "DRAWN_WIDTH", "VALUE"] * 2)
                    space, width, value, space2, width2, value2 = prop.arguments
                    self.assertEqual([f.source_text for f in prop.arguments],
                                     ["SPACE <= 7", "DRAWN_WIDTH > 2", "VALUE 4", "space >\n7 <= 12.25",
                                      "Drawn_Width >= 1 < 3.5", "value .08"])
                    bounds = [b for f in (space, width, space2, width2) for b in f.arguments]
                    self.assertEqual([(b.op, b.value.value) for b in bounds],
                                     [("<=", 7), (">", 2), (">", 7), ("<=", 12.25), (">=", 1), ("<", 3.5)])
                    for b in bounds:
                        self.assertIsInstance(b, ast.Constraint)
                        self.assertEqual(b.source_text.split(), [b.op, b.value.source_text])
                        self.assertEqual(b.end_offset, b.value.end_offset)
                    self.assertEqual((value.arguments[0].value, value2.arguments[0].value), (4, .08))

    def test_thickness(self):
        prefix = 'LAYER "Top Rail" 7\nRESISTANCE RHO "Top Rail" [2 4]\n'
        for a, b in (("-1.5e-2", "+.25"), ("3", "-2.5"), ("(3 + 4)", "(9 / 2)")):
            src = prefix + HEAD + ' "Top Rail"\nthickness ' + a + "\n" + b
            self.check(src)
            tree, _ = self.trees(src)
            layer, prop = tree.statements[-1].arguments
            self.assertIsInstance(layer, ast.StringLiteral)
            self.assertEqual((layer.value, layer.source_text), ("Top Rail", '"Top Rail"'))
            self.assertEqual((prop.kind, prop.source_text), ("THICKNESS", "thickness " + a + "\n" + b))
            self.assertEqual([x.source_text for x in prop.arguments], [a, b])
        src = HEAD + ' Sheet::"Line A" THICKNESS -1.2 3e-2'
        tree, _ = self.trees(src)
        layer, prop = tree.statements[0].arguments
        self.assertEqual((layer.name, layer.source_text), ("SHEET::Line A", 'Sheet::"Line A"'))
        self.assertEqual([x.value for x in prop.arguments], [-1.2, .03])

    def test_references(self):
        prefix = PREFIX + "VARIABLE Space::Low 5\nVARIABLE DriftAdj -1\n" + HEAD + " Rail "
        self.check(prefix + "THICKNESS Space::Low DriftAdj")
        self.check(prefix + "WIDTH SPACE > Space::Low DRAWN_WIDTH < (Space::Low / 2) VALUE DriftAdj")
        self.check(prefix + "SHEET SPACE < 1 DRAWN_WIDTH > 8 VALUE DriftAdj", INVALID, "DriftAdj")
        self.check(prefix + "THICKNESS 1 Drift", "semantic.reference.scalar_undefined", "Drift")
        self.check(prefix + "WIDTH SPACE > Gap DRAWN_WIDTH < 3 VALUE 1\nVARIABLE GAP 7",
                   "semantic.variable.before_definition", "Gap")
        self.check(prefix + "THICKNESS (2 / 0) 1", "semantic.numeric.domain", "(2 / 0)")
        self.check(HEAD + ' "" THICKNESS 0 0', INVALID, '""')
        self.check("RESISTANCE SHEET Missing [1]\n" + HEAD + " Missing THICKNESS -1 0",
                   "semantic.reference.undefined", "Missing")
        self.check(PREFIX + "LAYER Link 52\nEdges = INSIDE EDGE Rail Link\nRESISTANCE SHEET Edges [1]\n"
                   + HEAD + " Edges WIDTH " + ROW, "semantic.pex.polygon", "Edges")

    def test_intervals(self):
        prefix = PREFIX + HEAD + " Rail SHEET "
        for bad, code, site in (
            ("SPACE < -2 DRAWN_WIDTH > 3 VALUE 1", INVALID, "< -2"),
            ("SPACE > 1 DRAWN_WIDTH <= 0 VALUE 1", INVALID, "<= 0"),
            ("SPACE == 4 DRAWN_WIDTH > 2 VALUE 3", INTERVAL, "== 4"),
            ("SPACE < 3 DRAWN_WIDTH != 6 VALUE 1", INTERVAL, "!= 6"),
            ("SPACE > 4 <= 2 DRAWN_WIDTH > 0 VALUE 3", INTERVAL, "<= 2"),
            ("SPACE >= 4 <= 4 DRAWN_WIDTH > 0 VALUE 3", INTERVAL, "<= 4"),
            ("SPACE > 1 DRAWN_WIDTH > 2 >= 5 VALUE 3", INTERVAL, ">= 5"),
            ("SPACE > 1 DRAWN_WIDTH > 2 VALUE -.5", INVALID, "-.5"),
        ):
            with self.subTest(bad=bad):
                self.trees(prefix + bad)
                self.check(prefix + bad, code, site, strict=False)
        self.check(prefix + ROW + " SPACE >= 7 DRAWN_WIDTH <= 2 VALUE 0")
        self.check(prefix + ROW + " SPACE > 7 DRAWN_WIDTH > 2 VALUE 0")
        self.check(prefix + ROW + " SPACE >= 7 DRAWN_WIDTH < 4 VALUE 0",
                   "semantic.pex.variation_overlap", "SPACE >= 7")
        self.check(prefix + ROW + " SPACE <= 7 DRAWN_WIDTH < 3 VALUE 0",
                   "semantic.pex.variation_overlap", "SPACE <= 7")

    def test_resistance_coverage(self):
        layer = "LAYER Tech::Rail 9\n"
        use = HEAD + " Tech::Rail WIDTH " + ROW
        model = "RESISTANCE SHEET tech::rail [7]\n"
        self.check(layer + use + "\n" + model)
        self.check(layer + "RESISTANCE SHEET Other [7]\n" + use, MODEL, "Tech::Rail")
        self.check(layer + "#IFDEF Mode\n" + model + "#ELSE\n" + use + "\n#ENDIF", MODEL, "Tech::Rail")
        self.check(layer + "#IFDEF Mode\n" + model + "#ENDIF\n" + use, MODEL, "Tech::Rail",
                   strict=False, severity="warning")
        self.check(layer + "#IFDEF Mode\n" + model + "#ELSE\n" + model + "#ENDIF\n" + use)

    def test_adjacent_statements(self):
        for body in ("THICKNESS -3 4", "WIDTH " + ROW, "RHO {" + ROW + "}"):
            prefix = HEAD + " Rail " + body
            for tail in ("SPACE = COPY Rail", "WIDTH { COPY Rail }", "VALUE::dest = COPY Rail",
                         "SPACE AND Rail", "Post AND Rail", "LAYER Keep 52", HEAD + " Rail THICKNESS 1 2"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(prefix + gap + tail)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (prefix, tail))

    def test_false_heads(self):
        for src in ("PARASITIC = COPY Rail", "PARASITIC::Variation = COPY Rail", "PARASITIC { COPY Rail }"):
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertNotIsInstance(node, ast.Directive)
        for following in ("VARIATION = COPY Rail", "VARIATION { COPY Rail }", "VARIATION::New = COPY Rail"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    tree, _ = self.trees("PARASITIC" + gap + following)
                    first, second = tree.statements
                    self.assertIsInstance(first, ast.LayerRef)
                    self.assertEqual((first.source_text, second.source_text), ("PARASITIC", following))

    def test_invalid_shapes(self):
        self.check(HEAD, "semantic.directive.missing_argument", HEAD)
        for body, site in (
            ("9 WIDTH " + ROW, "9"), ("Rail", ""), ("Rail Unknown", "Unknown"),
            ("Rail WIDTH", ""), ("Rail SHEET {}", "}"), ("Rail WIDTH {", ""), ("Rail RHO {" + ROW, ""),
            ("Rail WIDTH SPACE 7 DRAWN_WIDTH > 2 VALUE 1", "7"),
            ("Rail WIDTH SPACE > DRAWN_WIDTH < 2 VALUE 1", "DRAWN_WIDTH"),
            ("Rail SHEET SPACE > 1 VALUE 5", "VALUE"),
            ("Rail RHO DRAWN_WIDTH > 4 SPACE < 1 VALUE 3", "DRAWN_WIDTH"),
            ('Rail RHO SPACE > 0 DRAWN_WIDTH < 1 VALUE "x"', '"x"'),
            ("Rail WIDTH { SPACE > 1 DRAWN_WIDTH < 3 VALUE }", "}"),
            ("Rail THICKNESS", ""), ("Rail THICKNESS 1", ""), ("Rail THICKNESS 2 3 4", "4"),
            ("Rail THICKNESS 1 [ bad = 3 ]", "["), ("Rail::", "::"), ("Rail\n::", "::"),
            ("Rail THICKNESS Gain -", "-"),
            ("Rail THICKNESS 1 deck::", "::"), ("Rail WIDTH " + ROW + " extra", "extra"),
        ):
            with self.subTest(body=body):
                self.check(HEAD + " " + body, SYNTAX, site)

    def test_recovery(self):
        for body in ("Rail", "Rail THICKNESS", "Rail THICKNESS 3", "Rail THICKNESS 1 [ bad = 2 ]",
                     "Rail WIDTH SPACE > 2 DRAWN_WIDTH <", "Rail RHO { " + ROW,
                     "Rail WIDTH SPACE > 1 DRAWN_WIDTH < 3 VALUE", "Rail WIDTH { SPACE > 1 VALUE 2 }"):
            bad = HEAD + " " + body
            for following in ("VALUE = COPY Rail", "SPACE::Next = COPY Rail", "WIDTH { COPY Rail }",
                              "Post AND Rail", "LAYER Keep 52"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = bad + gap + following
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))
