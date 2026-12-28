"""Contour input modes, named output bounds and grid semantics."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


_HEAD = "DFM SPEC CONTOUR"
_BASE = _HEAD + ' "PlanX" TraceX OUTPUT "Band A" >= 2'
_PROP = _HEAD + ' "PlanX" PROPERTY PointsX "DV" OUTPUT "Band A" > 2'
_LAYERS = "LAYER TraceX 5\nLAYER GuardX 12\n"
_CODE = "semantic.dfm_contour."


class DfmSpecContourTests(CrossParserChecks):
    def test_contour_references_and_grouped_inputs(self):
        spec = _BASE.replace("TraceX", "(TraceX OR GuardX) TraceX") + ' OUTPUT "Blue" <= 4'
        use = 'ResultX = DFM CONTOUR "planX"\nBlUe'
        src = _LAYERS + use + "\n" + spec + '\nResultY = DFM CONTOUR "PlanX" "Band A"'
        tree, _ = self.trees(src)
        self.check(src)
        first, second = tree.statements[2].expression.operands
        self.assertIsInstance(first, ast.StringLiteral)
        self.assertIsInstance(second, ast.TraceName)
        self.assertEqual((first.value, second.name, second.source_text), ("planX", "BlUe", "BlUe"))
        self.check(use, _CODE + "unknown_spec", '"planX"')
        other = spec.replace('"PlanX"', '"OtherX"')
        self.check(_LAYERS + _BASE + "\n" + other + "\n" + use, _CODE + "unknown_output", "BlUe")

    def test_contour_branch_visibility(self):
        src = _LAYERS + "#IFDEF VariantX\n" + _BASE
        use = '\n#ENDIF\nResultX = DFM CONTOUR "PlanX" "Band A"'
        self.check(src + use, _CODE + "conditional_spec", '"PlanX"')
        self.check(src + "\n#ELSE\n" + _BASE + use)
        self.check(src + "\n#ELSE\n" + _BASE.replace("Band A", "B") + use,
                   _CODE + "conditional_output", '"Band A"', strict=False, severity="warning")

    def test_contour_operation_recovery(self):
        for tail in ('', ' SpecX Blue', ' "" Blue', ' "SpecX"', ' "SpecX" ""', ' "SpecX" Blue ExtraX'):
            with self.subTest(tail=tail):
                src = "ResultX = DFM CONTOUR" + tail + "\nNextX = COPY TraceX"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, issues = parse_with_diagnostics(src)
                self.assertEqual(len(issues), 1)
                self.assertEqual(tree.statements[-1].source_text, "NextX = COPY TraceX")
                self.check(src.replace("COPY TraceX", "COPY 1"), "validation.parse_error",
                           src[issues[0].start_offset:issues[0].end_offset])

    def test_polygon_fields(self):
        src = ('dfm spec\ncontour "Fine Plan" TraceX "GuardX" 17\n'
               'output "Fast" < 8 >= (LimitX + 1) gradient\n'
               'output "Slow" == 4\ninside of\nlayer GuardX\n'
               'pix\nres .2 aperture .3 halo (LimitX / 10)')
        tree, _ = self.trees(src)
        spec, = tree.statements
        self.assertIsInstance(spec, ast.Directive)
        self.assertEqual((spec.keywords, spec.source_text), (_HEAD.split(), src))
        name, first, second, third, fast, slow, region, step, half, halo = spec.arguments
        self.assertIsInstance(name, ast.StringLiteral)
        self.assertEqual((name.value, name.source_text), ("Fine Plan", '"Fine Plan"'))
        self.assertEqual([type(x) for x in (first, second, third)],
                         [ast.LayerRef, ast.StringLiteral, ast.NumberLiteral])
        self.assertEqual((first.name, second.value, third.value), ("TRACEX", "GuardX", 17))
        self.assertEqual([opt.kind for opt in spec.arguments[4:]],
                         ["OUTPUT", "OUTPUT", "INSIDE OF LAYER", "PIX RES", "APERTURE", "HALO"])
        self.assertEqual(fast.source_text, 'output "Fast" < 8 >= (LimitX + 1) gradient')
        label, upper, lower, gradient = fast.arguments
        self.assertEqual((label.value, gradient.kind, gradient.arguments), ("Fast", "GRADIENT", []))
        self.assertEqual((upper.op, upper.value.value, upper.source_text), ("<", 8, "< 8"))
        self.assertEqual((lower.op, lower.value.op, lower.value.left.name), (">=", "+", "LIMITX"))
        self.assertEqual((slow.arguments[0].value, slow.arguments[1].op), ("Slow", "=="))
        self.assertEqual((region.source_text, region.arguments[0].name), ("inside of\nlayer GuardX", "GUARDX"))
        self.assertEqual((step.source_text, step.arguments[0].value, half.arguments[0].value),
                         ("pix\nres .2", .2, .3))
        self.assertEqual(halo.arguments[0].op, "/")
        self.check(_LAYERS + "VARIABLE LimitX 3\n" + src)

    def test_property_and_qualified_names(self):
        src = (_HEAD + ' "Plan B" PROPERTY Output::"MiX" "Field.X"\n'
               'OUTPUT "KeyX" != LimitX OUTPUT "KeyY" <= 3')
        tree, _ = self.trees(src)
        spec, = tree.statements
        name, prop, first, second = spec.arguments
        self.assertEqual((name.value, prop.kind, prop.source_text),
                         ("Plan B", "PROPERTY", 'PROPERTY Output::"MiX" "Field.X"'))
        layer, label = prop.arguments
        self.assertEqual((layer.name, label.value), ("OUTPUT::MiX", "Field.X"))
        self.assertEqual((first.arguments[1].op, second.arguments[1].op), ("!=", "<="))
        self.assertIn('Output::"MiX"', SvrfPrinter().emit(tree))
        self.assertEqual((layer.start_offset, label.end_offset), (src.index("Output::"), src.index("\n")))
        self.check(_PROP, "semantic.reference.undefined", "PointsX")

    def test_wrapped_and_adjacent(self):
        src = (_HEAD + ' "Mixed" Output::Fine OutputX OUTPUT "A" > 2 GRADIENT'
               ' INSIDE OF LAYER GuardX PIX RES AUTO APERTURE AUTO HALO 0')
        tree, _ = self.trees("\n".join(src.split()))
        self.assertTrue(tree.structurally_equal(parse(src, strict=True)))
        spec, = tree.statements
        self.assertEqual([x.name for x in spec.arguments[1:3]], ["OUTPUT::FINE", "OUTPUTX"])
        for field in spec.arguments[-3:-1]:
            auto, = field.arguments
            self.assertEqual((auto.kind, auto.arguments, auto.source_text), ("AUTO", [], "AUTO"))
        tree, _ = self.trees("DFM SPEC\nCONTOUR::PlanX = COPY TraceX")
        before, after = tree.statements
        self.assertEqual((before.source_text, after.name), ("DFM SPEC", "CONTOUR::PLANX"))
        for following in ("OUTPUT = TraceX", "Gradient { COPY TraceX }", "HALO AND TraceX",
                          "TraceX INSIDE GuardX", "Gradient INSIDE GuardX", "INSIDE CELL abc",
                          "APERTURE::AreaX = TraceX", "LAYER SpareX 4", "COPY TraceX", _PROP):
            with self.subTest(following=following):
                tree, _ = self.trees(_BASE + "\n" + following)
                spec, next_stmt = tree.statements
                self.assertEqual((spec.source_text, next_stmt.source_text), (_BASE, following))

    def test_numeric_contracts(self):
        prefix = _LAYERS + "VARIABLE PitchX .5\n" + _BASE
        for suffix in (" < 2", " PIX RES PitchX APERTURE 1.25 HALO 0",
                       " < (PitchX + 4) INSIDE OF LAYER GuardX",
                       " PIX RES 1000000 APERTURE 1000000", " PIX RES AUTO APERTURE AUTO HALO 2",
                       " PIX RES .1 APERTURE .15", ' OUTPUT "Other" <= 2 >= 1'):
            with self.subTest(suffix=suffix):
                self.check(prefix + suffix)
        for suffix, code, site in (
            (" < 1", "interval", "< 1"), (' OUTPUT "band a" < 1', "output", '"band a"'),
            (" PIX RES 0", "range", "0"), (" PIX RES 1000001", "range", "1000001"),
            (" APERTURE -1", "range", "-1"), (" APERTURE (1000000 + 1)", "range", "(1000000 + 1)"),
            (" PIX RES PitchX APERTURE .4", "grid", ".4"), (" APERTURE 1.25", "grid", "1.25"),
            (" HALO (0 - PitchX)", "halo", "(0 - PitchX)"),
        ):
            with self.subTest(suffix=suffix):
                self.check(prefix + suffix, _CODE + code, site)
        for strict, severity in ((True, "error"), (False, "warning")):
            self.check(prefix + ' INSIDE OF LAYER "Absent"', "semantic.reference.undefined",
                       '"Absent"', strict, severity)
            self.check(prefix + " HALO UnknownX", "semantic.reference.scalar_undefined",
                       "UnknownX", strict, severity)
            self.check(prefix + " < LimitY", "semantic.reference.scalar_undefined", "LimitY", strict, severity)

    def test_layer_sources(self):
        edge = _LAYERS + "LinesX = TraceX INSIDE EDGE GuardX\n"
        self.check(edge + _BASE.replace("TraceX", "LinesX"), _CODE + "polygon", "LinesX")
        self.check(edge + _BASE + " INSIDE OF LAYER LinesX", _CODE + "polygon", "LinesX")
        prefix = _LAYERS + "PointsX = "
        density = "DFM DENSITY TraceX >= 0 WINDOW 4 STEP 2"
        analyze = "DFM ANALYZE TraceX WINDOW 4 STEP 2 CENTERS"
        for producer in (density, analyze, density.replace("WINDOW 4 STEP 2", "WINDOW 5 4 STEP 2 2")):
            src = prefix + producer + "\n" + _PROP
            self.trees(src)
            self.check(src)
            self.check(src.replace('"DV"', '"Other"'), _CODE + "property", '"Other"')
        for producer in ("COPY TraceX", density + " 3", density.replace("STEP 2", "3"), analyze.removesuffix(" CENTERS"),
                         density.replace(">= 0", "> 1"), analyze.replace("STEP 2", "STEP 2 3")):
            with self.subTest(producer=producer):
                self.check(prefix + producer + "\n" + _PROP, _CODE + "source", "PointsX")
        self.check(_LAYERS + "#IFDEF A\nPointsX = COPY TraceX\n#ELSE\nPointsX = " +
                   density + "\n" + _PROP + "\n#ENDIF")

    def test_invalid_shapes_and_recovery(self):
        bad = [
            _HEAD, _HEAD + ' "" TraceX OUTPUT "A" > 2', _BASE.replace('"PlanX"', "PlanX"),
            _BASE.replace("TraceX ", ""), _BASE.split(" OUTPUT")[0], _BASE.replace('"Band A"', "Bad"),
            _BASE.replace('"Band A"', '""'), _BASE.replace(">= 2", "2"), _BASE.removesuffix("2"),
            _BASE + " > 1", _BASE + " < 8 > 3", _BASE + " GRADIENT GRADIENT", _BASE + " INSIDE",
            _BASE + " INSIDE OF Missing", _BASE + " PIX 2", _BASE + ' PIX RES "2"',
            _BASE + " HALO AUTO", _BASE + " HALO (AUTO)", _BASE + " APERTURE 3 PIX RES 2",
            _BASE + " PIX RES AUTO PIX RES 2", _BASE + ' HALO 1 OUTPUT "Other" < 2',
            _BASE + '\nOUTPUT "Broken" >\nPIX RES 1\nAPERTURE 2', _BASE + " Extra",
            _PROP.replace('"DV"', "DV"), _PROP.replace("PointsX ", ""), _PROP + " GRADIENT",
            _PROP + "\nINSIDE OF LAYER TraceX", _PROP + " PIX RES 2", _PROP + " APERTURE AUTO",
            _PROP + " HALO 1",
        ]
        for body in bad:
            with self.subTest(body=body):
                self.assert_recovery(body, "Keep = TraceX")
        for following in ("LAYER SpareX 7", "COPY TraceX", "A AND B", "OUTPUT { COPY TraceX }", _PROP):
            with self.subTest(following=following):
                self.assert_recovery(_BASE + " HALO", following)
        self.assert_recovery("DFM SPEC", "CONTOUR::PlanX = COPY TraceX", separator=" ")

    def assert_recovery(self, body, following, separator="\n"):
        src = body + separator + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, errors = parse_with_diagnostics(src)
        self.assertEqual([e.code for e in errors], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body.rstrip(), following))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            native = json.loads(self.native(src, "--ast", "--spans"))
            first, final = native["statements"]
            for n, other in ((error, first), (kept, final)):
                self.assertEqual((n.start_offset, n.end_offset), offsets(other))
