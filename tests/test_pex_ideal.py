"""Typed ideal layers, resistance expressions and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_ideal
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX IDEAL"


class PexIdealTests(CrossParserChecks):
    def test_located_fields(self):
        for raw, expected, value in (
            ("wireLo", ast.LayerRef("WIRELO"), ""),
            ('"XCELL"', ast.StringLiteral("XCELL"), "2.5e-3"),
            ('xCell::"Wide Line"', ast.LayerRef("XCELL::Wide Line"), "gain::r * 2"),
        ):
            with self.subTest(layer=raw):
                body = "pEx\nIdeal " + raw + ("\n " + value if value else "")
                tree, _ = self.trees("  " + body + " // end")
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                layer, *rest = node.arguments
                self.assertTrue(layer.structurally_equal(expected))
                self.assertEqual(layer.source_text, raw)
                self.assertEqual([v.source_text for v in rest], [value] if value else [])
                if value:
                    self.assertIsInstance(rest[0], ast.BinaryOp if "*" in value else ast.NumberLiteral)
                roles = annotate_expression_contexts(tree)
                self.assertEqual(list(pex_ideal.fields(node)), list(zip(("layer", "scalar"), node.arguments)))
                for role, field in pex_ideal.fields(node):
                    self.assertEqual(roles.semantic_context_for(field), role)

    def test_keyword_collisions_and_boundaries(self):
        for body in (HEAD + " WireA", HEAD + " WireA .75"):
            for tail in ("XCELL = COPY 1", "IDEAL { COPY 1 }", "LEFTA AND RIGHTA", "AND LEFTA RIGHTA",
                         "(LEFTA) AND RIGHTA", "LAYER Track 17", HEAD + " XCELL YES"):
                with self.subTest(body=body, tail=tail):
                    tree, _ = self.trees(body + " " + tail)
                    node, kept = tree.statements
                    self.assertEqual((node.source_text, kept.source_text), (body, tail))
                    if tail.startswith(HEAD):
                        self.assertEqual(kept.keywords, ["PEX", "IDEAL", "XCELL"])
        for prefix, tail in (("PEX", "IDEAL::Name = COPY 1"), (HEAD, "XCELL = COPY 1"),
                             (HEAD, "XCELL { COPY 1 }")):
            tree, _ = self.trees(prefix + " " + tail)
            first, kept = tree.statements
            self.assertEqual((first.keywords, kept.source_text), (prefix.split(), tail))

    def test_validation(self):
        prefix = "LAYER Track 65\nVARIABLE knob 2\n" + HEAD + " "
        for suffix in ("Track", '"Track" 0', "track knob\n * 1.5"):
            self.check(prefix + suffix)
        self.check(HEAD + "\nLAYER Track 65", "semantic.directive.missing_argument", HEAD)
        self.check(prefix + '""', "semantic.directive.invalid_value", '""')
        self.check(prefix + '"Other"', "semantic.reference.undefined", '"Other"')
        self.check(prefix + "Other", "semantic.reference.undefined", "Other", strict=False, severity="warning")
        self.check(prefix + "Track unknownR", "semantic.reference.scalar_undefined", "unknownR")
        self.check(prefix + "Track 3 / 0", "semantic.numeric.domain", "3 / 0")

    def test_malformed_fields_keep_next_assignment(self):
        for suffix, site in (("27", "27"), ("(WireA)", "("), ("Lib::", "::"), ("WireA cost:", ":"),
                             ('WireA "3"', '"3"'), ('WireA (2 + "bad")', "("), ("WireA 2\n+", "2"),
                             ("WireA 2 5", "5"), ("WireA [ Inner = 9 ]", "[")):
            with self.subTest(suffix=suffix):
                body, tail = HEAD + " " + suffix, "Keep = COPY 1"
                src = body + "\n" + tail
                self.check(src, "validation.parse_error", site)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (body, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                    self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                    self.assertEqual((right["type"], offsets(right)),
                                     (type(kept).__name__, (len(body)+1, len(src))))
