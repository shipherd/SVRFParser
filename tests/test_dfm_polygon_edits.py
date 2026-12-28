"""Polygon edits: operand roles, option ownership and recovery."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_DEFS = "LAYER Panel 3\nLAYER Rim 4\nLAYER Multi 3 4\nVARIABLE StepX 2\n"


class PolygonEditTests(CrossParserChecks):
    def operation(self, body):
        src = _DEFS + "Result = " + body + "\nExterior = Panel"
        tree, _ = self.trees(src)
        self.check(src)
        result, following = tree.statements[-2:]
        op = result.expression
        self.assertIsInstance(op, ast.DRCOp)
        self.assertEqual((op.source_text, op.constraints, following.name), (body, [], "EXTERIOR"))
        return op

    def test_deviation_and_optional_direction(self):
        for mode in ("", "iNterior", "EXterIor"):
            with self.subTest(mode=mode):
                op = self.operation(("DfM deAngle Multi .125 " + mode).rstrip())
                layer, deviation = op.operands
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertIsInstance(deviation, ast.NumberLiteral)
                self.assertEqual((op.op, layer.name, deviation.value), ("DFM DEANGLE", "MULTI", 0.125))
                self.assertEqual((layer.source_text, deviation.source_text), ("Multi", ".125"))
                if mode:
                    flag, = op.modifiers
                    self.assertIsInstance(flag, ast.GeometryOption)
                    self.assertEqual((flag.kind, flag.arguments, flag.source_text), (mode.upper(), [], mode))
                else:
                    self.assertEqual(op.modifiers, [])

    def test_merge_and_nested_expressions(self):
        op = self.operation("dfm MeRGe (Panel OR Rim)")
        layer, = op.operands
        self.assertEqual((op.op, op.modifiers, layer.op), ("DFM MERGE", [], "OR"))
        self.assertEqual(layer.source_text, "(Panel OR Rim)")
        op = self.operation("DFM DEANGLE (DFM MERGE Panel) StepX / 2 exterior")
        layer, deviation = op.operands
        self.assertEqual((layer.op, deviation.op, deviation.left.name), ("DFM MERGE", "/", "STEPX"))
        self.assertEqual(SvrfPrinter().emit(op), "DFM DEANGLE (DFM MERGE PANEL) (STEPX / 2) EXTERIOR")

    def test_wrapped_arguments_and_qualified_names(self):
        sep = "\r\n // split\r\n "
        body = sep.join(("dfm", "deangle", "Mask", "StepX", "interior"))
        tree, _ = self.trees("X = " + body + "\nY = DFM\nMERGE\nInterior::Tiles")
        first, second = (s.expression for s in tree.statements)
        self.assertEqual(first.source_text, body)
        self.assertEqual([x.source_text for x in first.operands], ["Mask", "StepX"])
        self.assertEqual(first.modifiers[0].source_text, "interior")
        self.assertEqual(second.operands[0].name, "INTERIOR::TILES")

    def test_infix_and_statement_boundaries(self):
        for body in ("DFM MERGE Panel", "DFM DEANGLE Panel 1", "DFM DEANGLE Panel 1 EXTERIOR"):
            with self.subTest(body=body):
                tree, _ = self.trees("R { " + body + " OR Rim\n" + body +
                                     "\nInterior AND Rim\nExterior = Rim\nDFM MERGE Rim }")
                union, edit, separate, assignment, following = tree.statements[0].body
                self.assertEqual((union.op, union.left.source_text, edit.source_text), ("OR", body, body))
                self.assertEqual((separate.left.name, assignment.name, following.op),
                                 ("INTERIOR", "EXTERIOR", "DFM MERGE"))

    def assert_recovery(self, body, following="Keep = Rim"):
        src = "Broken = DFM " + body + "\n" + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        broken, keep = tree.statements
        self.assertIsInstance(broken, ast.ErrorNode)
        self.assertEqual(keep.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            bad, good = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((bad["type"], good["type"], offsets(good)),
                             ("ErrorNode", type(keep).__name__, (keep.start_offset, keep.end_offset)))

    def test_invalid_options_and_operands(self):
        for body in (
            "DEANGLE INTERIOR 1", "DEANGLE Panel\nEXTERIOR", 'DEANGLE Panel "step"',
            "DEANGLE Panel (StepX + 1", "DEANGLE Panel 1 +", "DEANGLE Panel BY 1",
            *("DEANGLE Panel 1 " + tail for tail in (
                "INTERIOR INTERIOR", "EXTERIOR\nINTERIOR", "INTERIOR EXTERIOR", "SKEW",
                "BY 2", "3", "< 4", "UNKNOWN", "[x = 2]")),
            "MERGE (Panel OR Rim", "MERGE Panel Rim", "MERGE Panel 2", "MERGE Panel > 1",
            "MERGE Panel INTERIOR", "MERGE Panel BY 1", "MERGE Panel [x = 2]",
        ):
            with self.subTest(body=body):
                self.assert_recovery(body)

    def test_missing_fields_keep_next_statement(self):
        for body in ("DEANGLE", "DEANGLE Panel", "MERGE"):
            for following in ("Interior = Rim", "Exterior { COPY Rim }", "Panel OR Rim", "DFM MERGE Rim"):
                with self.subTest(body=body, following=following):
                    self.assert_recovery(body, following)

    def test_layer_kinds_and_references(self):
        prefix = _DEFS + "Edges = ANGLE Panel == 90\nErrors = EXT Panel < 2\nResult = DFM "
        for template in ("MERGE {}", "DEANGLE {} 1"):
            for layer in ("Edges", "Errors", "2.5", "1048576"):
                with self.subTest(op=template, layer=layer):
                    self.check(prefix + template.format(layer), "semantic.dfm_geometry.layer_kind", layer)
            self.check(prefix + template.format("Missing"), "semantic.reference.undefined", "Missing")
            self.check(prefix + template.format("Panel") + "\nMore = DFM SEGMENT Result 1",
                       "semantic.dfm_segment.layer_kind", "Result")

    def test_deviation_diagnostics(self):
        prefix = _DEFS + "Result = DFM DEANGLE Panel "
        for value in ("0", "-0.25", "(StepX - 2)"):
            with self.subTest(value=value):
                self.check(prefix + value + " INTERIOR", "semantic.dfm_deangle.deviation", value)
        self.check(prefix + "(StepX / 0)", "semantic.numeric.domain", "(StepX / 0)")
        self.check(prefix + "Missing", "semantic.reference.scalar_undefined", "Missing")
