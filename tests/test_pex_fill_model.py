"""Typed fill models, scalar bounds and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX FILL MODEL"
LAYERS = "LAYER Rail 47\nLAYER Post 48\n"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexFillModelTests(CrossParserChecks):
    def test_switch_and_wrapped_parameters(self):
        off = "pex\nFill model // switch\r\n nO"
        fields = ["rAiL", "4.25e-1", ".09", "0.00", "0"]
        model = " // split\r\n  ".join(["pEx", "fill", "MODEL", *fields])
        for rows in ((off, model), (model, off)):
            src = LAYERS + " ".join(rows)
            tree, _ = self.trees(src)
            self.check(src)
            nodes = tree.statements[2:]
            self.assertEqual([n.source_text for n in nodes], list(rows))
            for node in nodes:
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
            switch, = nodes[rows.index(off)].arguments
            self.assertIsInstance(switch, ast.GeometryOption)
            self.assertEqual((switch.kind, switch.arguments, switch.source_text), ("NO", [], "nO"))
            args = nodes[rows.index(model)].arguments
            self.assertEqual([a.source_text for a in args], fields)
            self.assertIsInstance(args[0], ast.LayerRef)
            self.assertEqual(args[0].name, "RAIL")
            for value, text in zip(args[1:], fields[1:], strict=True):
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(value.value, float(text))

    def test_quoted_and_qualified_fields(self):
        prefix = 'LAYER "NO" 12\nLAYER No::Rail 13\nVARIABLE NO::part .125\nVARIABLE GapA 4\n'
        src = prefix + HEAD + ' "NO" NO::part * 2 GapA 0 0 ' + HEAD + " no::Rail No::part GapA / 2 0 0"
        self.check(src)
        tree, _ = self.trees(src)
        first, second = tree.statements[-2:]
        self.assertIsInstance(first.arguments[0], ast.StringLiteral)
        self.assertEqual(first.arguments[0].value, "NO")
        self.assertEqual(first.arguments[1].left.name, "NO::PART")
        self.assertEqual(first.arguments[1].source_text, "NO::part * 2")
        layer, ratio, spacing, *_ = second.arguments
        self.assertEqual((layer.name, layer.source_text), ("NO::RAIL", "no::Rail"))
        self.assertEqual((ratio.name, ratio.source_text), ("NO::PART", "No::part"))
        self.assertEqual((spacing.op, spacing.left.name, spacing.right.value), ("/", "GAPA", 2))
        tree, _ = self.trees(HEAD + ' layer::"Upper Rail" (rate::"Low End" / 2) .2 0 0')
        layer, ratio, *_ = tree.statements[0].arguments
        self.assertEqual((layer.name, ratio.left.name), ("LAYER::Upper Rail", "RATE::Low End"))

    def test_layer_and_scalar_references(self):
        prefix = LAYERS + "VARIABLE shareA .12\n"
        self.check(prefix + HEAD + ' "" 0 0 0 0', INVALID, '""')
        self.check(prefix + HEAD + ' "Wrong Layer" 0 0 0 0', "semantic.reference.undefined", '"Wrong Layer"')
        self.check(prefix + "EdgesA = INSIDE EDGE Rail Post\n" + HEAD + " EdgesA 0 0 0 0",
                   "semantic.pex.polygon", "EdgesA")
        self.check(prefix + "Plate = COPY Rail\n" + HEAD + " Plate shareA 0 0 0")
        self.check(prefix + HEAD + " Rail .4 badGap 0 0", "semantic.reference.scalar_undefined", "badGap")
        self.check(prefix + HEAD + " Rail .4 0 0 kindA\nVARIABLE KINDA 2",
                   "semantic.variable.before_definition", "kindA")
        self.check(prefix + HEAD + " Rail .4 0 (3 / 0) 0", "semantic.numeric.domain", "(3 / 0)")

    def test_numeric_domains(self):
        prefix = LAYERS + "VARIABLE smallA -.2\nVARIABLE wholeA 3\n" + HEAD + " Rail "
        for values in ("0 0 0 0", ".9999 .001 0 0", "wholeA / 4 0 1.25 wholeA", ".25 0 0 (6 / 2)"):
            with self.subTest(values=values):
                self.trees(prefix + values)
                self.check(prefix + values)
        for values, site in (
            ("-.01 0 0 0", "-.01"), ("1 0 0 0", "1"), ("1.01 .1 0 0", "1.01"),
            ("wholeA / 2 0 0 0", "wholeA / 2"), (".25 -3 0 0", "-3"),
            (".25 smallA 0 0", "smallA"), (".25 0 -.01 0", "-.01"),
            (".25 0 (smallA * 2) 0", "(smallA * 2)"), (".25 .1 0 -2", "-2"),
            (".25 .1 0 1.5", "1.5"), (".25 .1 0 (wholeA / 2)", "(wholeA / 2)"),
        ):
            with self.subTest(values=values):
                self.trees(prefix + values)
                self.check(prefix + values, INVALID, site, strict=False)
        self.check(prefix + "0 (wholeA - 4) 0 0", INVALID, "(wholeA - 4)")

    def test_invalid_fields(self):
        for body, site in (
            ("", ""), ("YES", ""), ("NO NO", "NO"), ("no Rail .22 0 0 0", "Rail"),
            ("NO 5", "5"), ("12 0 0 0 0", "12"), ("(Rail) .22 0 0 0", "("),
            ("Rail", ""), ("Rail 0", ""), ("Rail .22 .5", ""), ("Rail .22 .5 0", ""),
            ("Rail .22 .5 -", "-"), ("Rail .22 .5 0 +", "+"),
            ('Rail ".22" .5 0 0', '".22"'), ("Rail (NO) 0 0 0", "("),
            ("Rail .22 NO 0 0", "NO"), ('Rail .22 0 ("0") 0', "("),
            ("Rail .22 0 0 [ tmp = 1 ]", "["), ("Rail .22 0 0 0 8", "8"),
            ("Rail .22 0 0 0\nExtra", "Extra"), ("Rail::", "::"), ("Rail .22 GapA:", ":"),
        ):
            with self.subTest(body=body):
                self.check((HEAD + " " + body).rstrip(), SYNTAX, site)

    def test_adjacent_statements(self):
        for row in (HEAD + " NO", HEAD + " Rail .25 0 0 0"):
            for following in ("NO = COPY Rail", "No::dest = COPY Rail", "MODEL { COPY Rail }",
                              "Post AND Rail", "AND Post Rail", "1 AND Rail", "(Post) AND Rail",
                              "LAYER More 49", HEAD + " NO"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (row, following))

    def test_recovery(self):
        for body in ("", "Rail", "Rail .22 0 0", "Rail\n.22\n0\n-", "Rail .22\n*",
                     "Rail .22 0 [ tmp = 3 ]", "NO\nExtra", "Rail::", "Rail\n::", "Rail .22 gapA:"):
            bad = (HEAD + " " + body).rstrip()
            for tail in ("NO = COPY Rail", "No::dest = COPY Rail", "MODEL { COPY Rail }",
                         "Post AND Rail", "LAYER More 49", HEAD + " NO"):
                for gap in (("\n",) if body.endswith(":") else (" ", "\n")):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        src = bad + gap + tail
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad + gap), len(src))))
