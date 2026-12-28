"""Numeric resistance fields and adjacent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX RESISTANCE PARAMETERS "


class PexResistanceParametersAccuracyTests(CrossParserChecks):
    def test_grouped_arithmetic_and_wrapped_options(self):
        prefix = "LAYER WireA 41\nLAYER WireB 42\nVARIABLE TC2::factor 4\n"
        for layers, options in (
            ("WireA", (("TC1", "(-.25) * 2"), ("TC2", "(TC2::factor + 1)\n/ 2"),
                       ("MAXRATIO", "(1 + .5) ^ 2"))),
            ("WireA WireB", (("RSH", "(TC2::factor) / 2"), ("MAXLENGTH", "ABS(-2)"),
                             ("MAXAREA", "(3.5e-2 + .1) * MAX(1, 2)"))),
        ):
            row = HEAD + layers + "".join("\n" + key + " " + value for key, value in options)
            tree, _ = self.trees(prefix + row)
            self.check(prefix + row)
            node = tree.statements[-1]
            self.assertEqual(node.source_text, row)
            self.assertEqual([(opt.kind, opt.arguments[0].source_text) for opt in node.arguments
                              if isinstance(opt, ast.GeometryOption)], list(options))

    def test_prefix_operation_does_not_take_a_parameter(self):
        for body in ("WireA", "WireA ALLANGLE", "WireA TC1 2", "WireA TC2 (3 + 1)",
                     "WireA WireB RSH .2 MAXLENGTH 1 MAXAREA 2 * scaleX",
                     "WireA WireB TRIM_VIAS MERGE"):
            row = HEAD + body
            for tail in ("AND X Y", "NOT INSIDE X Y", "AND X > 1", "NOT RECTANGLE X"):
                with self.subTest(body=body, tail=tail):
                    tree, _ = self.trees(row + " " + tail)
                    self.assertEqual([s.source_text for s in tree.statements], [row, tail])

    def test_option_spelling_as_operation_input(self):
        for body in ("WireA", "WireA TC1 2", "WireA WireB TRIM_VIAS YES"):
            row = HEAD + body
            for tail in ("TC2 COPY", "MAXAREA AREA > 3", "RSH SIZE BY .2", "ALLANGLE RECTANGLE",
                         "TRIM_VIAS AND > 1", "X AND TC2", "(X) LENGTH > 2"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        self.assertEqual([s.source_text for s in tree.statements], [row, tail])

    def test_function_like_qualifier_before_grouped_input(self):
        row = HEAD + "WireA TC1 MAX::factor"
        tail = "(TC2) AREA > 2"
        tree, _ = self.trees(row + " " + tail)
        node, kept = tree.statements
        self.assertEqual((node.source_text, kept.source_text), (row, tail))
        value, = node.arguments[-1].arguments
        self.assertIsInstance(value, ast.LayerRef)
        self.assertEqual(value.name, "MAX::FACTOR")

    def test_rejected_scalar_does_not_claim_next_statement(self):
        for body, tail in (("WireA TC1 1 +", "MAXAREA AREA > 3"),
                           ("WireA TC1 (X AND Y)", "TC2 = COPY X"),
                           ("WireA TC1 (2 + )", "X AND Y"),
                           ("WireA TC1 (2 + )\nTC2 .3", "X AND Y"),
                           ("WireA TC1 3 + gain::", "TC2 = COPY X"),
                           ("WireA WireB RSH 1", "MAXLENGTH COPY"),
                           ("WireA WireB RSH (2 + ) MAXLENGTH 3 MAXAREA 5", "X AND Y"),
                           ("WireA WireB RSH 1 MAXLENGTH", "MAXAREA SIZE BY 1"),
                           ("WireA WireB TRIM_VIAS", "YES COPY")):
            bad = HEAD + body
            for gap in (" ", "\n"):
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

    def test_unclosed_quoted_numeric_component(self):
        for field in ('TC1 gain::"bad', "MAXLENGTH 2 + gain::'bad"):
            self.check(HEAD + "WireA " + field, "validation.parse_error", field[-4:])
