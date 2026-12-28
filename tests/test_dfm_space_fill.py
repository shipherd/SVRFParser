"""Independent DFM SPACE and FILL grammar and validation checks."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


LAYERS = "LAYER A 1\nLAYER B 2\nLAYER C 3\nVARIABLE Gap 5\n"
SPEC = ("DFM SPEC FILL Plan\nINSIDE OF LAYER A\nINITIAL FILLREGION\n"
        'FILLSHAPE OUTPUT First "shape" OUTPUT Second "pattern"\n')
SHAPE = 'DFM SPEC FILL SHAPE "Tile" RECTFILL 0 0 1 1\n'
STACK = "DFM SPEC FILL Plan FILLSTACK "


class FillStackTests(CrossParserChecks):
    def test_guide_header_and_ordinary_names(self):
        for header, variant, name, size in (
            ('guide "Marker"', "GUIDE", "Marker", 0),
            ('GUIDE "MASK"', "GUIDE", "MASK", 0),
            ('"GUIDE" "MASK"', "", "GUIDE", 1),
            ("GUIDE", "", "GUIDE", 0),
            ("Guide::Mask", "", "GUIDE::MASK", 0),
        ):
            with self.subTest(header=header):
                tree, _ = self.trees("DFM SPEC FILL " + header + "\nLAYER Rail 10")
                spec, following = tree.statements
                self.assertEqual((spec.variant, spec.name, len(spec.arguments)), (variant, name, size))
                self.assertEqual(following.source_text, "LAYER Rail 10")

    def test_tied_outputs_and_vias(self):
        src = (SHAPE + STACK + '"Group" OUTPUT 1 Low "Tile" Alt "Tile"\n'
               'OUTPUT 3 VIA UNBOUNDED Mid "Tile" Spare "Tile" OUTPUT 8 High "Tile"\n'
               'Result = DFM FILL Plan Low Alt Mid Spare High Alt')
        tree, _ = self.trees(src)
        self.assertEqual([len(c.arguments) for c in tree.statements[1].body], [1, 5, 7, 3])
        self.check(src)
        for nonselector in ("Tile", '"Group"', "Fake"):
            self.check(src + " " + nonselector, "semantic.dfm_fill.output", nonselector)

    def test_numbering_and_group_limits(self):
        for text, code, site in (
            ('"Group" OUTPUT Low "Tile"', "stack_number", 'OUTPUT Low "Tile"'),
            ('OUTPUT 3 Low "Tile" OUTPUT 3 High "Tile"', "stack_number", "3"),
            ('OUTPUT 0 Low "Tile"', "stack_number", "0"),
            ('OUTPUT 1.5 Low "Tile"', "stack_number", "1.5"),
            ('OUTPUT Low "Tile" High', "stack_pair", 'OUTPUT Low "Tile" High'),
            ('OUTPUT UNBOUNDED Low "Tile"', "stack_unbounded", "FILLSTACK"),
            ("", "stack_count", "FILLSTACK"),
        ):
            with self.subTest(text=text):
                self.check(SHAPE + STACK + text, "semantic.dfm_fill." + code, site)
        many = SHAPE + STACK + 'OUTPUT Low "Tile" ' * 56
        self.check(many)
        self.check(many + 'OUTPUT High "Tile"', "semantic.dfm_fill.stack_count", "FILLSTACK")
        self.check(SHAPE + STACK + 'OUTPUT 1 Low "Tile" FILLSTACK OUTPUT 1 High "Tile"')

    def test_shape_scope_and_excluded_options(self):
        src = STACK + 'OUTPUT Low "Tile"\n'
        self.check(src + SHAPE)
        self.check(src, "semantic.dfm_fill.unknown_shape", '"Tile"')
        self.check('#IFDEF UseIt\n' + SHAPE + '#ENDIF\n' + src,
                   "semantic.dfm_fill.conditional_shape", '"Tile"')
        self.check('#IFDEF UseIt\n' + SHAPE + '#ELSE\n' + SHAPE + '#ENDIF\n' + src)
        self.check('DFM SPEC FILL SHAPE "Tile" STRIPE 1\n' + src,
                   "semantic.dfm_fill.stack_stripe", '"Tile"')
        prefix = LAYERS + SHAPE + src + "Result = DFM FILL Plan "
        self.check(prefix + 'COMPRESS TEXTTAG "name"', "semantic.dfm_fill.stack_option", 'TEXTTAG "name"')
        self.check(prefix + "Low BLOCKOUT A", "semantic.dfm_fill.stack_option", "BLOCKOUT A")

    def test_regular_pattern_is_not_a_stack(self):
        src = 'DFM SPEC FILL Plan RECTFILL OUTPUT Bottom 0 0 1 1\nResult = DFM FILL Plan '
        self.check(src + "Bottom")
        self.check(src + "Other", "semantic.dfm_fill.output", "Other")

    def test_stack_shape_quotes_and_substitutions(self):
        self.check(SHAPE + STACK + 'OUTPUT Low Tile', "semantic.dfm_fill.stack_pair", "Tile")
        self.check(SHAPE + STACK + 'OUTPUT 3 Low "Tile" Alt Tile', "semantic.dfm_fill.stack_pair", "Tile")
        self.check(SHAPE + STACK + 'OUTPUT Low "Tile"')
        self.check(STACK + 'OUTPUT Low $ShapeArg')
        self.check('DMACRO Build ShapeArg {\n' + STACK + 'OUTPUT Low ShapeArg\n}')
        self.check('#IFDEF Skip\n#ELSE\nDMACRO Build ShapeArg {\n' + STACK + 'OUTPUT Low ShapeArg\n}\n#ENDIF')
        self.check('DMACRO Build Tile {\nX = COPY Tile\n}\n' + SHAPE + STACK + 'OUTPUT Low Tile',
                   "semantic.dfm_fill.stack_pair", "Tile")

    def test_unnamed_geometry_has_no_selectors(self):
        use = "\nResult = DFM FILL Plan"
        for pattern in ("RECTFILL 0 0 1 1", 'RECTFILL "Cell" 0 0 1 1',
                        "POLYFILL 0 0 2 0 2 2 0 2", "STRETCHFILL 0 0 1 1 3 0 1", "STRIPE 1"):
            with self.subTest(pattern=pattern):
                src = "DFM SPEC FILL Plan " + pattern + use
                self.check(src)
                self.check(src + " Unknown", "semantic.dfm_fill.output", "Unknown")
        self.check("DFM SPEC FILL Plan RECTFILL 0 0 1 1 RECTFILL OUTPUT Lo 0 0 2 2" + use + " Lo")

    def test_incomplete_and_dynamic_outputs_remain_open(self):
        use = "\nResult = DFM FILL Plan Which"
        for body in ("", "INITIAL FILLREGION", "RECTFILL", "RECTFILL 0 0", "FILLSHAPE",
                     "RECTFILL OUTPUT", "RECTFILL OUTPUT $OutArg 0 0 1 1", 'RECTFILL "Cell" 0 0 1',
                     "RECTFILL 0 0 1 1 RECTFILL", "RECTFILL OUTPUT Lo 0 0",
                     "RECTFILL 0 0 1 1\n#IFDEF Other\nRECTFILL OUTPUT Which 0 0 2 2\n#ENDIF"):
            with self.subTest(body=body):
                self.check("DFM SPEC FILL Plan " + body + use)
        self.check("DMACRO Build OutArg {\nDFM SPEC FILL Plan RECTFILL OUTPUT OutArg 0 0 1 1" + use + "\n}")
        self.check("DFM SPEC FILL Plan RECTFILL 0 0 1 1\nDMACRO Pick Which {" + use + "\n}")

    def test_bounded_output_per_regular_pattern(self):
        for primitive, payload in (("RECTFILL", "0 0 1 1"), ("POLYFILL", "0 0 2 0 2 2 0 2"),
                                   ("STRETCHFILL", "0 0 1 1 3 0 1"), ("FILLSHAPE", '"Tile"')):
            with self.subTest(primitive=primitive):
                src = SHAPE + "DFM SPEC FILL Plan " + primitive + " OUTPUT UNBOUNDED Lo " + payload
                self.check(src, "semantic.dfm_fill.unbounded", primitive)
                self.check(src + " OUTPUT UNBOUNDED Hi " + payload, "semantic.dfm_fill.unbounded", primitive)
                self.check(src + " OUTPUT Hi " + payload)
                self.check(src + "\n#IFDEF Other\nOUTPUT Hi " + payload + "\n#ENDIF")
        prefix = "DFM SPEC FILL Plan RECTFILL OUTPUT UNBOUNDED Lo "
        self.check(prefix + "0 0")
        self.check(prefix + "0 0 1 1 OUTPUT Hi")
        self.check("DFM SPEC FILL Plan RECTFILL OUTPUT Hi 0 0 2 2 OUTPUT UNBOUNDED Lo 0 0 1 1")
        self.check(prefix + '0 0 1 1 FILLSHAPE OUTPUT Hi "Tile"', "semantic.dfm_fill.unbounded", "RECTFILL")


class DfmSpaceAndFill(CrossParserChecks):
    def test_distance_and_shielding_have_separate_bounds(self):
        src = (LAYERS + "X = DFM SPACE A [B] >= 0.1 < Gap\nBY ENC HORIZONTAL VERTICAL\n"
               "MEASURE ALL COUNT >= 1 <= 3 BY LAYER B NOT CONNECTED GRID (Gap / 2)\nY = COPY A")
        tree, _ = self.trees(src)
        self.check(src)
        op = tree.statements[-2].expression
        self.assertEqual([x.source_text for x in op.operands], ["A", "[B]"])
        self.assertEqual(op.operands[1].mode, "positive")
        self.assertEqual([c.source_text for c in op.constraints], [">= 0.1", "< Gap"])
        self.assertEqual([f.kind for f in op.modifiers], [
            "BY ENC", "HORIZONTAL", "VERTICAL", "MEASURE ALL", "COUNT", "BY LAYER", "NOT CONNECTED", "GRID"])
        self.assertEqual([c.source_text for c in op.modifiers[4].arguments], [">= 1", "<= 3"])
        self.assertEqual(op.modifiers[5].arguments[0].name, "B")
        self.assertEqual(op.modifiers[-1].arguments[0].source_text, "(Gap / 2)")

    def test_space_output_and_references(self):
        for inputs in ("A [B]", "[A] B", "(A OR C) [B]"):
            src = LAYERS + "X = DFM SPACE " + inputs + " < 5 BY EXT\nY = RECTANGLE ENCLOSURE X B GOOD 1 1 1 1"
            with self.subTest(inputs=inputs):
                tree, _ = self.trees(src)
                op = tree.statements[-2].expression
                self.assertEqual(sum(isinstance(x, ast.EdgeDirectedLayer) for x in op.operands), 1)
                self.check(src, "semantic.rectangle_enclosure.layer_kind", "X")
        src = LAYERS + "X = DFM SPACE A < 2 ALL REGION\nY = RECTANGLE ENCLOSURE X B GOOD 1 1 1 1"
        self.check(src)
        self.check(src.replace(" REGION", ""), "semantic.rectangle_enclosure.layer_kind", "X")
        self.check(LAYERS + "X = DFM SPACE A B < 2 ALL NOT CONNECTED\nCONNECT X B",
                   "semantic.connect.dependent_layer", "X")
        self.check(LAYERS + "X = DFM SPACE A B < 2 ALL COUNT <= Missing",
                   "semantic.reference.scalar_undefined", "Missing")

    def test_space_diagnostics(self):
        for body, code, site in (
            ("A >= 1 ALL", "upper_bound", ">= 1"),
            ("A B < 5 ALL COUNT != 0", "upper_bound", "!= 0"),
            ("A < 0 BY INT", "range", "< 0"),
            ("A >= Gap < 4 BY INT", "interval", "< 4"),
            ("A B == 2 BY ENC COUNT > 2 <= 2", "interval", "<= 2"),
            ("A B < 5 ALL BY LAYER C", "shield", "C"),
            ("A < 5 ALL BY LAYER A", "shield", "A"),
            ("[A] < 2 BY EXT REGION", "region", "REGION"),
            ("[A] [B] < 2 BY EXT", "edge_output", "[B]"),
            ("(A) B < 2 BY EXT", "edge_output", "(A)"),
            ("A < 1 BY ENC", "enclosure", "BY ENC"),
            ("A < 3 ALL GRID (Gap-5)", "grid", "(Gap-5)"),
            ("(EXT A < 4) < 3 ALL", "layer_kind", "(EXT A < 4)"),
        ):
            with self.subTest(body=body):
                self.check(LAYERS + "X = DFM SPACE " + body, "semantic.dfm_space." + code, site)

    def test_filter_axis_and_method(self):
        for layer, choice, valid in (
            ("A", "BY INT HORIZONTAL", True),
            ("(ANGLE A == 90)", "BY INT HORIZONTAL", True),
            ("(ANGLE A == 0)", "BY INT VERTICAL", True),
            ("(ANGLE A == 0)", "BY INT HORIZONTAL", False),
            ("A B", "BY INT HORIZONTAL", False),
            ("A", "BY EXT HORIZONTAL", False),
            ("A", "BY INT HORIZONTAL VERTICAL", False),
            ("A", "BY INT", False),
        ):
            with self.subTest(layer=layer, choice=choice):
                src = LAYERS + "X = DFM SPACE " + layer + " < 5 " + choice + " REGION RECTANGLE_FILTER"
                self.check(src, None if valid else "semantic.dfm_space.filter", "RECTANGLE_FILTER")

    def test_fill_outputs_and_prefix(self):
        src = (LAYERS + SPEC + 'X = DFM FILL Plan First "Second" COLOR MiXeD\n'
               'VERSION (Gap - 1) COMPRESS "Cell_"\n'
               'Y = DFM FILL "Plan" HLAYER VERSION 4 COMPRESS "Cell_"\n'
               'Z = DFM FILL Plan COMPRESS TEXTTAG "a tag"')
        tree, _ = self.trees(src)
        self.check(src)
        x, y, z = [n.expression for n in tree.statements[-3:]]
        self.assertEqual([a.source_text for a in x.operands], ["Plan", "First", '"Second"'])
        self.assertEqual([m.kind for m in x.modifiers], ["COLOR", "VERSION", "COMPRESS"])
        self.assertEqual(x.modifiers[0].arguments[0].name, "MiXeD")
        self.assertEqual(x.modifiers[2].arguments[0].value, "Cell_")
        self.assertEqual(y.modifiers[0].kind, "HLAYER")
        self.assertEqual(z.modifiers[-1].arguments[0].value, "a tag")

    def test_fill_constraints(self):
        for tail, code, site in (
            ("Missing", "output", "Missing"),
            ("First HLAYER COMPRESS", "outputs", "HLAYER"),
            ("VERSION 0 COMPRESS", "version", "0"),
            ("VERSION (Gap / 2) COMPRESS", "version", "(Gap / 2)"),
            ("VERSION 2", "compress", "VERSION 2"),
            ("COMPRESS ENVELOPE BOUNDARY", "envelope", "ENVELOPE BOUNDARY"),
            ('First COMPRESS TEXTTAG "bad"', "outputs", 'TEXTTAG "bad"'),
            ("First Second BLOCKOUT C", "blockout", "BLOCKOUT C"),
            ("First COLOR Mask BLOCKOUT C", "blockout", "BLOCKOUT C"),
            ("First BLOCKOUT (ANGLE A == 90)", "layer_kind", "(ANGLE A == 90)"),
        ):
            with self.subTest(tail=tail):
                self.check(LAYERS + SPEC + "X = DFM FILL Plan " + tail, "semantic.dfm_fill." + code, site)
        self.check(LAYERS + SPEC + "X = DFM FILL Plan First BLOCKOUT Missing",
                   "semantic.reference.undefined", "Missing")
        for mode in ("EXACT", "BOUNDARY", "(Gap + 2)"):
            src = LAYERS + SPEC + "X = DFM FILL Plan ENVELOPE " + mode
            self.trees(src)
            self.check(src)

    def test_specification_visibility_and_boundaries(self):
        site = "X = DFM FILL Plan First"
        self.check(LAYERS + "LAYER Plan 8\n" + site, "semantic.dfm_fill.unknown_spec", "Plan")
        self.check(LAYERS + "#IFDEF Switch\n" + SPEC + "#ENDIF\n" + site,
                   "semantic.dfm_fill.conditional_spec", "Plan")
        self.check(LAYERS + "#IFDEF Switch\n" + SPEC + "#ELSE\n" + SPEC + "#ENDIF\n" + site)
        macro = LAYERS + SPEC + "DMACRO Make SpecArg Which {\nX = DFM FILL "
        self.check(macro + "SpecArg Which\n}")
        self.check(macro + "Plan Which\n}")
        self.check(macro + "Absent Which\n}", "semantic.dfm_fill.unknown_spec", "Absent")
        self.check(macro + "Plan Unknown\n}", "semantic.dfm_fill.output", "Unknown")
        src = (LAYERS + SPEC + site + "\nCOLOR = COPY A\n"
               "X2 = DFM SPACE A < 2 ALL NOT B\nCOUNT = COPY B\nGRID::Ref = COPY C")
        tree, _ = self.trees(src)
        self.assertEqual([x.name for x in tree.statements[-5:]], ["X", "COLOR", "X2", "COUNT", "GRID::REF"])
        self.assertEqual(tree.statements[-3].expression.op, "NOT")
        for suffix in ("", " COMPRESS", " First", "\nFirst Second"):
            with self.subTest(suffix=suffix):
                source = "X = DFM FILL Plan" + suffix + "\nA NOT INSIDE B"
                tree, _ = self.trees(source)
                first, second = tree.statements
                self.assertEqual((first.expression.op, second.op), ("DFM FILL", "NOT INSIDE"))
                self.assertEqual(len(first.expression.operands), 1 if suffix == " COMPRESS" else 1 + len(suffix.split()))

    def test_recovery_keeps_the_next_assignment(self):
        for bad in (
            "SPACE A", "SPACE A < 1", "SPACE A < 1 BY WIDTH", "SPACE A B C < 1 ALL",
            "SPACE A < 1 BY INT COUNT", "SPACE A < 1 ALL GRID", "SPACE A < 1 ALL BY LAYER",
            "SPACE A < 1 ALL COUNT < 1 HORIZONTAL", "SPACE A < 1 ALL RECTANGLE_FILTER",
            "SPACE A < 1 ALL VERTICAL HORIZONTAL", "SPACE A < 1 ALL CONNECTED NOT CONNECTED",
            "SPACE A < 1 ALL GRID 2 3", "SPACE A < 1 ALL MEASURE", "SPACE [A < 1 BY EXT",
            "SPACE (A < 1 BY INT", "FILL", "FILL S COLOR", "FILL S COLOR COLOR",
            "FILL S VERSION COMPRESS", "FILL S COMPRESS VERSION 3", "FILL S COMPRESS HLAYER",
            "FILL S BLOCKOUT", "FILL S ENVELOPE", "FILL S COMPRESS TEXTTAG", 'FILL S COMPRESS "x" "y"',
            "FILL S COMPRESS 123",
            "EXT [A < 1 BY EXT",
        ):
            with self.subTest(bad=bad):
                src = "X = " + ("" if bad.startswith("EXT ") else "DFM ") + bad + "\nNext = COPY B"
                with self.assertRaises(ParseError):
                    parse(src, strict=True)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                broken, following = tree.statements
                self.assertIsInstance(broken, ast.ErrorNode)
                self.assertEqual(following.name, "NEXT")
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.native(src, "--strict", "--ast", rc=1)
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
