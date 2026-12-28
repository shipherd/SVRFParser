"""Typed PEX slot controls, scalar domains and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX SLOTS HANDLING"
INVALID = "semantic.directive.invalid_value"
SYNTAX = "validation.parse_error"


class PexSlotsTests(CrossParserChecks):
    def test_off_and_layer_names(self):
        for layer, name in (("", None), ("RouteA", "ROUTEA"), ("Off::track", "OFF::TRACK"),
                            ('Count_Threshold:"Thin Foil"', "COUNT_THRESHOLD:Thin Foil"),
                            ('"AREA_RATIO"', "AREA_RATIO"), ("layer:8", "LAYER:8")):
            with self.subTest(layer=layer):
                body = HEAD + (" " + layer if layer else "") + " oFf"
                tree, _ = self.trees("  " + body + " // end")
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.keywords, node.source_text), (HEAD.split(), body))
                *layers, option = node.arguments
                if layer:
                    field, = layers
                    self.assertEqual(field.source_text, layer)
                    if layer.startswith('"'):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual(field.value, name)
                    else:
                        self.assertIsInstance(field, ast.LayerRef)
                        self.assertEqual(field.name, name)
                else:
                    self.assertEqual(layers, [])
                self.assertIsInstance(option, ast.GeometryOption)
                self.assertEqual((option.kind, option.source_text, option.arguments), ("OFF", "oFf", []))
        self.check(HEAD + " OFF")
        self.check('LAYER "OFF" 27\n' + HEAD + ' "OFF" OFF')

    def test_threshold_options_and_spans(self):
        count = ("Count_Threshold", "0")
        area = ("area_Ratio", ".625")
        shape = ("SHAPE_factor", "+1.875e0")
        for options in ((count,), (count, area), (count, shape), (count, area, shape)):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(options=options, gap=gap):
                    body = gap.join(["pex", "Slots", "handling", *(word for pair in options for word in pair)])
                    src = "  " + body + " // end"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    for option, (key, raw) in zip(node.arguments, options, strict=True):
                        self.assertIsInstance(option, ast.GeometryOption)
                        self.assertEqual((option.kind, option.source_text), (key.upper(), key + gap + raw))
                        child, = option.arguments
                        self.assertEqual((child.source_text, child.end_offset), (raw, option.end_offset))
                        if raw.startswith("+"):
                            self.assertIsInstance(child, ast.UnaryOp)
                            self.assertEqual(child.op, "+")
                            self.assertEqual(child.operand.start_offset, child.start_offset + 1)
                            child, raw = child.operand, raw[1:]
                        self.assertIsInstance(child, ast.NumberLiteral)
                        self.assertEqual((child.value, child.source_text), (float(raw), raw))
                        self.assertEqual(option.end_offset, child.end_offset)

    def test_layer_and_scalar_references(self):
        prefix = "LAYER Foil 13\nLAYER Clip 14\nVARIABLE Off::limit 6\nVARIABLE partRatio .25\n"
        src = prefix + HEAD + " Foil COUNT_THRESHOLD Off::limit\n+ 1 AREA_RATIO partRatio SHAPE_FACTOR (3 / 2)"
        self.check(src)
        tree, _ = self.trees(src)
        layer, count, area, shape = tree.statements[-1].arguments
        self.assertEqual((layer.name, layer.source_text), ("FOIL", "Foil"))
        self.assertEqual(count.arguments[0].left.name, "OFF::LIMIT")
        self.assertEqual(area.arguments[0].name, "PARTRATIO")
        self.assertIsInstance(shape.arguments[0], ast.BinaryOp)
        self.trees(HEAD + ' COUNT_THRESHOLD Off::"Local Count" SHAPE_FACTOR (gain::"Cold Side" * 3)')
        self.check(prefix + HEAD + ' "" OFF', INVALID, '""')
        self.check(prefix + HEAD + ' "Absent" OFF', "semantic.reference.undefined", '"Absent"')
        self.check(prefix + "EdgesA = INSIDE EDGE Foil Clip\n" + HEAD + " EdgesA COUNT_THRESHOLD 4",
                   "semantic.pex.polygon", "EdgesA")
        self.check(prefix + HEAD + " COUNT_THRESHOLD minHoles", "semantic.reference.scalar_undefined", "minHoles")
        self.check(prefix + HEAD + " COUNT_THRESHOLD 4 AREA_RATIO pct\nVARIABLE PCT .8",
                   "semantic.variable.before_definition", "pct")
        self.check(prefix + HEAD + " COUNT_THRESHOLD 5 SHAPE_FACTOR (2 / 0)", "semantic.numeric.domain", "(2 / 0)")

    def test_domains(self):
        prefix = "VARIABLE offsetA -3\nVARIABLE partA .75\n" + HEAD + " COUNT_THRESHOLD "
        for suffix in ("0", "2.0 AREA_RATIO 0", "3e2 AREA_RATIO 1", "4 * partA SHAPE_FACTOR 1.25"):
            self.check(prefix + suffix)
        for suffix, site in (("-7", "-7"), ("+.125", "+.125"), ("offsetA", "offsetA"),
                             ("(5 / 2)", "(5 / 2)"), ("7 AREA_RATIO -.1", "-.1"),
                             ("3 AREA_RATIO partA * 2", "partA * 2")):
            with self.subTest(suffix=suffix):
                self.trees(prefix + suffix)
                self.check(prefix + suffix, INVALID, site, strict=False)

    def test_malformed_clauses(self):
        for suffix, site in (
            ("", ""), (" Foil", ""), (" 9 OFF", "9"), (" Foil Clip OFF", "Clip"),
            (" AREA_RATIO .25", "AREA_RATIO"), (" Foil SHAPE_FACTOR 1", "SHAPE_FACTOR"),
            (" OFF 1", "1"), (" OFF\nCOUNT_THRESHOLD 4", "COUNT_THRESHOLD"),
            (" OFF AREA_RATIO .4", "AREA_RATIO"), (" COUNT_THRESHOLD", ""),
            (" COUNT_THRESHOLD AREA_RATIO .2", "AREA_RATIO"), (' COUNT_THRESHOLD "2"', '"2"'),
            (" COUNT_THRESHOLD (OFF)", "("), (" COUNT_THRESHOLD 2 3", "3"),
            (" COUNT_THRESHOLD 2 COUNT_THRESHOLD 3", "COUNT_THRESHOLD"),
            (" COUNT_THRESHOLD 2 AREA_RATIO", ""), (" COUNT_THRESHOLD 2 AREA_RATIO .5 AREA_RATIO .8", "AREA_RATIO"),
            (" COUNT_THRESHOLD 2 AREA_RATIO SHAPE_FACTOR .2", "SHAPE_FACTOR"),
            (" COUNT_THRESHOLD 2 SHAPE_FACTOR", ""), (" COUNT_THRESHOLD 2 SHAPE_FACTOR 2\nSHAPE_FACTOR 3", "SHAPE_FACTOR"),
            (" COUNT_THRESHOLD 2 SHAPE_FACTOR 2 AREA_RATIO .5", "AREA_RATIO"),
            (" COUNT_THRESHOLD 2 SHAPE_FACTOR_extra 3", "SHAPE_FACTOR_extra"),
            (" COUNT_THRESHOLD 2\nOFF", "OFF"), (" COUNT_THRESHOLD [ x = 2 ]", "["),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, SYNTAX, site)

    def test_following_statements(self):
        for suffix in (" OFF", " Foil COUNT_THRESHOLD 2", " COUNT_THRESHOLD 3 AREA_RATIO .25"):
            body = HEAD + suffix
            for following in ("AREA_RATIO = COPY Foil", "Shape_Factor::a = COPY Foil", "SHAPE_FACTOR { COPY Foil }",
                              "AREA_RATIO AND Foil", "Foil AND Clip", "AND Foil Clip", "LAYER Other 3", HEAD + " Foil OFF"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, following))

    def test_recovery(self):
        for suffix in ("", " Foil", " Foil COUNT_THRESHOLD", " COUNT_THRESHOLD 2 AREA_RATIO",
                       " COUNT_THRESHOLD 3\n+", " OFF\nAREA_RATIO\n.5", " COUNT_THRESHOLD [ x = 4 ]"):
            for following in ("OFF = COPY Foil", "AREA_RATIO { COPY Foil }", "Clip AND Foil", "LAYER Keep 17"):
                for gap in (" ", "\n"):
                    with self.subTest(suffix=suffix, following=following, gap=gap):
                        self.assert_recovery(HEAD + suffix, gap, following)
        for suffix in (" Foil::", " COUNT_THRESHOLD Off::", " COUNT_THRESHOLD 2 SHAPE_FACTOR part::"):
            body = HEAD + suffix
            following = "Keep = COPY Foil"
            self.check(body + "\n" + following, SYNTAX, "::")
            self.assert_recovery(body, "\n", following)

    def assert_recovery(self, body, gap, following):
        src = body + gap + following
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, following))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(body + gap), len(src))))
