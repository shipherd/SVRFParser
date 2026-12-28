"""Typed capacitance limits, fringe prerequisites and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_cap_parameters
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CAP = "PEX CAPACITANCE PARAMETERS"
GATE = "PEX GATE FRINGE SINGLE"
LAYERS = "LAYER Bloom 71\nLAYER Rail 72\nLAYER Tab 73\n"
DEVICE = "DEVICE MOS Bloom Tab Rail\n"
MAPPING = "PEX MAP SHORT GateModel Bloom (1)\n"
CONNECT = "CONNECT Bloom\n"
SYNTAX = "validation.parse_error"
INVALID = "semantic.directive.invalid_value"
DUPLICATE = "semantic.pex.duplicate_cap_parameters"


class PexCapParametersTests(CrossParserChecks):
    def test_wrapped_options_and_spans(self):
        for gap in (" ", " // split\r\n    "):
            for side in ("Top", "bottom"):
                with self.subTest(gap=gap, side=side):
                    src = gap.join(["pex", "Capacitance", "Parameters", 'Layer::"Soft Case"',
                                    "maxWidth", "4.2e-2", "MaxSpacing", ".067", "Thickness_Align", side])
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, CAP.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    target, width, spacing, alignment = node.arguments
                    self.assertIsInstance(target, ast.TraceName)
                    self.assertEqual((target.name, target.source_text), ('Layer::"Soft Case"',) * 2)
                    for field, word, raw in ((width, "maxWidth", "4.2e-2"), (spacing, "MaxSpacing", ".067"),
                                             (alignment, "Thickness_Align", side)):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.source_text), (word.upper(), word + gap + raw))
                        value, = field.arguments
                        self.assertEqual((value.start_offset, value.end_offset),
                                         (src.index(raw), src.index(raw) + len(raw)))
                        if field is alignment:
                            self.assertIsInstance(value, ast.GeometryOption)
                            self.assertEqual((value.kind, value.arguments), (side.upper(), []))
                        else:
                            self.assertIsInstance(value, ast.NumberLiteral)
                            self.assertEqual(value.value, float(raw))
                    self.assertEqual(list(pex_cap_parameters.fields(node)),
                                     [("literal", target), ("scalar", width.arguments[0]),
                                      ("scalar", spacing.arguments[0])])

    def test_calibrated_names_and_expressions(self):
        prefix = "VARIABLE tune::gain 7\nVARIABLE delta 2\n"
        src = prefix + CAP + ' "MAXWIDTH" MAXWIDTH (tune::gain - delta)\n / 2 MAXSPACING +.13'
        self.check(src)
        tree, _ = self.trees(src)
        name, width, spacing = tree.statements[-1].arguments
        self.assertIsInstance(name, ast.StringLiteral)
        self.assertEqual(name.value, "MAXWIDTH")
        self.assertIsInstance(width.arguments[0], ast.BinaryOp)
        self.assertEqual(width.arguments[0].source_text, "(tune::gain - delta)\n / 2")
        self.assertEqual(spacing.arguments[0].source_text, "+.13")
        tree, _ = self.trees(CAP + ' MaxSpacing::3 MAXWIDTH maxwidth::"High Limit"\n * 2 MAXSPACING Layer:gap')
        target, width, spacing = tree.statements[0].arguments
        self.assertEqual((target.name, width.arguments[0].left.name, spacing.arguments[0].name),
                         ("MaxSpacing::3", "MAXWIDTH::High Limit", "LAYER:GAP"))
        self.check(CAP + ' "" MAXWIDTH 5', INVALID, '""')
        for key in ("MAXWIDTH", "MAXSPACING"):
            base = prefix + CAP + " ExternalModel " + key + " "
            for raw in ("0", "-.4", "(delta - 2)", "1 - tune::gain"):
                with self.subTest(key=key, raw=raw):
                    self.trees(base + raw)
                    self.check(base + raw, INVALID, raw, strict=False)
            self.check(base + "1 / 0", "semantic.numeric.domain", "1 / 0")
            self.check(base + "missing", "semantic.reference.scalar_undefined", "missing")
            self.check(base + "later\nVARIABLE LATER 4", "semantic.variable.before_definition", "later")

    def test_per_model_conflicts(self):
        first = CAP + " Stack::TraceA MAXWIDTH 7\n"
        second = CAP + ' "stack::tracea" MAXSPACING .18'
        self.check(first + second, DUPLICATE, '"stack::tracea"', strict=False)
        self.check(first + CAP + " Stack::TraceB MAXSPACING 1")
        branch = "#IFDEF FaceA\n" + first
        self.check(branch + "#ELSE\n" + second + "\n#ENDIF")
        self.check(branch + "#ENDIF\n" + second, DUPLICATE, '"stack::tracea"', strict=False, severity="warning")
        self.check(branch + "#ELSE\n" + first + "#ENDIF\n" + second, DUPLICATE, '"stack::tracea"', strict=False)

    def test_seed_list(self):
        src = 'pex gate // mode\n fringe single\nlayer::"Long Label" // seed\n "Rail" mask:42'
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertEqual(node.keywords, GATE.split())
        self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
        for arg, raw, expected in zip(node.arguments, ('layer::"Long Label"', '"Rail"', "mask:42"),
                                      (ast.LayerRef("LAYER::Long Label"), ast.StringLiteral("Rail"),
                                       ast.LayerRef("MASK:42")), strict=True):
            self.assertTrue(arg.structurally_equal(expected))
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))
        self.assertEqual(list(pex_cap_parameters.fields(node)), [("layer", a) for a in node.arguments])
        self.check(GATE + ' ""', INVALID, '""')
        src = (LAYERS + "LAYER kit::Bud 74\n" + GATE + ' "bloom"\nKit::Bud\n'
               + DEVICE + "DEVICE MOS kit::Bud Tab Rail\nCONNECT Bloom kit::Bud\n"
               "PEX MAP SHORT GateModel Bloom (1) kit::Bud (2)")
        self.trees(src)
        self.check(src)

    def test_seed_requirements(self):
        use = GATE + " Bloom"
        for code, needed, other in (
            ("semantic.pex.device_seed", DEVICE, "DEVICE MOS Tab Bloom Rail\n"),
            ("semantic.pex.required_mapping", MAPPING, "PEX MAP Bloom Tab (Bloom)\n"),
            ("semantic.pex.lvs_layer", CONNECT, "CONNECT Tab Rail\n"),
        ):
            with self.subTest(code=code):
                prefix = LAYERS + (DEVICE + MAPPING + CONNECT).replace(needed, "")
                self.check(prefix + other + use, code, "Bloom", strict=False)
                branch = prefix + "#IFDEF VariantA\n" + needed
                self.check(branch + "#ENDIF\n" + use, code, "Bloom", strict=False, severity="warning")
                self.check(branch + "#ELSE\n" + needed + "#ENDIF\n" + use)
        src = LAYERS + "Sides = INSIDE EDGE Rail Tab\n" + GATE + " Sides"
        self.check_diagnostics(src, [("semantic.pex." + code, "error", src.rindex("Sides"), len(src))
                                     for code in ("polygon", "device_seed", "required_mapping", "lvs_layer")])

    def test_boundaries(self):
        for row in (CAP + " Fog MAXWIDTH (1 + 2)", CAP + " Fog MAXSPACING 8 THICKNESS_ALIGN TOP",
                    GATE + " Bloom Rail"):
            for tail in ("CAPACITANCE ORDER Wire Strip", "PEX RESISTANCE PARAMETERS Wire TC2 .1",
                         CAP + " Mist MAXWIDTH 7", GATE + " Tab", "LAYER Fresh 45", "COPY Wire",
                         "MAXWIDTH = COPY Wire", "THICKNESS_ALIGN { COPY Wire }", "MaxSpacing::A = COPY Wire",
                         "MAXSPACING AND Strip", "AND Wire Strip", "(Wire OR Strip) AND Tab",
                         "Wire COPY", "Wire AREA > 3"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))
        self.check(LAYERS + CAP + " Rail MAXSPACING 4 CAPACITANCE ORDER Rail Tab "
                   "PEX RESISTANCE PARAMETERS Rail MAXLENGTH 3")

    def test_invalid_fields(self):
        for command in (CAP, GATE):
            self.check(command + "\nLAYER Fresh 9", "semantic.directive.missing_argument", command)
            for raw, site in (("17", "17"), ("Bad::", "::"), ("(Bloom)", "("), ("[ tmp = 1 ]", "[")):
                self.check(command + " " + raw, SYNTAX, site)
        for body, site in (
            ("MAXWIDTH 5", "MAXWIDTH"), ("Fog", ""), ("Fog THICKNESS_ALIGN TOP", "THICKNESS_ALIGN"),
            ("Fog Mist MAXWIDTH 5", "Mist"), ("Fog MAXSPACING", ""), ('Fog MAXWIDTH "5"', '"5"'),
            ("Fog MAXWIDTH MAXSPACING 2", "MAXSPACING"), ("Fog MAXWIDTH (MAXSPACING)", "("),
            ("Fog MAXWIDTH 2\nMAXWIDTH 5", "MAXWIDTH"), ("Fog MAXSPACING 1 MAXWIDTH 2", "MAXWIDTH"),
            ("Fog MAXWIDTH 4 THICKNESS_ALIGN", ""), ("Fog MAXWIDTH 4 THICKNESS_ALIGN Middle", "Middle"),
            ('Fog MAXWIDTH 4 THICKNESS_ALIGN "TOP"', '"TOP"'), ("Fog MAXWIDTH 4 THRESHOLD 5", "THRESHOLD"),
            ("Fog MAXWIDTH 4 THICKNESS_ALIGN TOP THICKNESS_ALIGN BOTTOM", "THICKNESS_ALIGN"),
            ("Fog MAXWIDTH 4 TC1 .1", "TC1"), ("Fog MAXWIDTH 4 6", "6"),
        ):
            with self.subTest(body=body):
                self.check(CAP + " " + body, SYNTAX, site)

    def test_recovery(self):
        for bad in (CAP + " Tune MAXWIDTH 4\nMAXSPACING", CAP + " Tune MAXWIDTH 4 +",
                    CAP + " Tune MAXSPACING 4\n+", CAP + " Tune MAXWIDTH 2 THICKNESS_ALIGN",
                    CAP + " Tune MAXWIDTH (gain + )", CAP + " Tune MAXWIDTH [ scratch = 2 ]",
                    CAP + " Tune MAXWIDTH 2 MAXWIDTH 3", CAP + " Tune MAXWIDTH bad::",
                    CAP + " Tune MAXWIDTH 2 + bad::", CAP + " Tune MAXWIDTH 4\nMAXSPACING::",
                    GATE + " Bloom broken:", GATE + " Bad?", GATE + " 3", GATE + " [ scratch = 7 ]"):
            for gap in (" ", "\n"):
                for tail in ("LAYER Keep 102", "MAXWIDTH = COPY Rail", "Top { COPY Rail }", "Left AND Rail",
                             "THICKNESS_ALIGN::Keep = COPY Rail", "CAPACITANCE ORDER TopMetal", "Rail AREA > 5"):
                    with self.subTest(bad=bad, gap=gap, tail=tail):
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
