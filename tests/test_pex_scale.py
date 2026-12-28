"""PEX scale fields, scalar domains and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


COUPLING = "PEX SCALE COUPLING"
RESISTANCE = "PEX SCALE RESISTANCE"
MAGNIFY = "PEX MAGNIFY"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
DUPLICATE = "semantic.pex.duplicate_magnify"


class PexScaleTests(CrossParserChecks):
    def test_layers_base_and_factor_sites(self):
        for command, fields, expected in (
            (COUPLING, ("routeA", "routeA", ".375"),
             (ast.LayerRef("ROUTEA"), ast.LayerRef("ROUTEA"), ast.NumberLiteral(.375))),
            (COUPLING, ('stack::"Inner Face"', "bAsE", "2.5e-1"),
             (ast.LayerRef("STACK::Inner Face"), ast.GeometryOption("BASE", []), ast.NumberLiteral(.25))),
            (COUPLING, ("lib:routeA", '"BASE"', "0"),
             (ast.LayerRef("LIB:ROUTEA"), ast.StringLiteral("BASE"), ast.NumberLiteral(0))),
            (COUPLING, ('"Top Face"', "base::RouteB", "2"),
             (ast.StringLiteral("Top Face"), ast.LayerRef("BASE::ROUTEB"), ast.NumberLiteral(2))),
            (RESISTANCE, ("layer::Track", "3.125"),
             (ast.LayerRef("LAYER::TRACK"), ast.NumberLiteral(3.125))),
        ):
            for gap in (" ", " // field\r\n  "):
                with self.subTest(fields=fields, gap=gap):
                    src = gap.join([*command.lower().split(), *fields])
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, command.split())
                    self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
                    pos = 0
                    for field, raw, want in zip(node.arguments, fields, expected, strict=True):
                        self.assertTrue(want.structurally_equal(field))
                        pos = src.index(raw, pos)
                        self.assertEqual((field.start_offset, field.end_offset), (pos, pos + len(raw)))
                        pos += len(raw)

    def test_uniform_and_directional_magnification(self):
        for axes in (False, True):
            for prop in (False, True):
                with self.subTest(axes=axes, prop=prop):
                    values = ["scaleX\n.72", "ScaleY\n1.4"] if axes else ["1.625"]
                    fields = values + (["property"] if prop else [])
                    src = "  pex\nmagnify\n" + "\n".join(fields)
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertEqual(node.keywords, MAGNIFY.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, len(src)))
                    for field, raw in zip(node.arguments, fields, strict=True):
                        self.assertEqual(field.source_text, raw)
                        if raw == "property":
                            self.assertIsInstance(field, ast.GeometryOption)
                            self.assertEqual((field.kind, field.arguments), ("PROPERTY", []))
                            continue
                        if axes:
                            self.assertIsInstance(field, ast.GeometryOption)
                            key, raw = raw.split()
                            self.assertEqual(field.kind, key.upper())
                            field, = field.arguments
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual((field.value, field.source_text), (float(raw), raw))

    def test_layer_and_scalar_roles(self):
        prefix = 'LAYER Track 17\nLAYER "BASE" 18\nVARIABLE gain::x .375\n'
        rows = [COUPLING + ' track "BASE" 0', COUPLING + ' track BASE -2.25',
                RESISTANCE + ' track gain::x', MAGNIFY + ' SCALEX gain::x SCALEY gain::x * 2 PROPERTY']
        src = prefix + " ".join(rows)
        tree, _ = self.trees(src)
        self.check(src)
        self.assertEqual([s.source_text for s in tree.statements[-4:]], rows)
        x, y, _ = tree.statements[-1].arguments
        self.assertEqual(x.arguments[0].name, "GAIN::X")
        self.assertIsInstance(y.arguments[0], ast.BinaryOp)
        tree, _ = self.trees(MAGNIFY + ' SCALEX property::"First Axis" SCALEY layer::y')
        x, y = tree.statements[0].arguments
        self.assertEqual((x.arguments[0].name, y.arguments[0].name), ("PROPERTY::First Axis", "LAYER::Y"))
        self.check(prefix + COUPLING + " track Other 3", "semantic.reference.undefined", "Other")
        self.check(prefix + RESISTANCE + ' "Unknown Layer" 2', "semantic.reference.undefined", '"Unknown Layer"')
        self.check(prefix + RESISTANCE + " track unknownGain", "semantic.reference.scalar_undefined", "unknownGain")
        self.check(MAGNIFY + " zoom\nVARIABLE ZOOM 2", "semantic.variable.before_definition", "zoom")
        for row in (COUPLING + ' "" BASE 1', COUPLING + ' Track "" 2', RESISTANCE + ' "" 3'):
            self.check(prefix + row, INVALID, '""')

    def test_magnify_domain(self):
        for field in ("0", "-.75", "(2 - 4)", "gain", "gain * 3"):
            for start in ("", "SCALEX .5 SCALEY "):
                with self.subTest(field=field, start=start):
                    src = "VARIABLE gain 0\n" + MAGNIFY + " " + start + field + " PROPERTY"
                    self.trees(src)
                    self.check(src, INVALID, field)
        src = MAGNIFY + " SCALEX -2.5 SCALEY 0"
        self.check_diagnostics(src, [(INVALID, "error", src.index(s), src.index(s) + len(s))
                                     for s in ("-2.5", "0")])
        self.check(MAGNIFY + " 2 / 0", "semantic.numeric.domain", "2 / 0")

    def test_magnify_once_per_branch(self):
        first = MAGNIFY + " 1.625"
        other = MAGNIFY + " SCALEX .75 SCALEY 1.25 PROPERTY"
        for row in (first, other):
            self.check(first + "\n" + row, DUPLICATE, row)
        src = "#IFDEF useA\n" + first + "\n#ELSE\n" + other + "\n#ENDIF"
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + first, DUPLICATE, first)
        self.check("#IFDEF useA\n" + first + "\n#ENDIF\n" + other, DUPLICATE, other,
                   strict=False, severity="warning")

    def test_adjacent_statements(self):
        for row in (COUPLING + " Track BASE .4", RESISTANCE + " Track 2", MAGNIFY + " 1.2"):
            for tail in ("PROPERTY = COPY Track", "SCALEY { COPY Track }", "BASE::out = COPY Track",
                         "PROPERTY::rule { COPY Track }", "Track AND Gate", "LAYER Keep 22"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))

    def test_legacy_minimum_arguments(self):
        for row in (COUPLING, RESISTANCE, RESISTANCE + " Missing"):
            for tail in ("", "\nLAYER Keep 19"):
                with self.subTest(row=row, tail=tail):
                    self.trees(row + tail)
                    self.check(row + tail, MISSING, row)

    def test_malformed_fields(self):
        for row, site in (
            (MAGNIFY, ""), (MAGNIFY + " SCALEX 2", ""), (MAGNIFY + " SCALEX 2 SCALEY", ""),
            (MAGNIFY + " SCALEY 3 SCALEX 2", "SCALEY"), (MAGNIFY + " PROPERTY", "PROPERTY"),
            (MAGNIFY + " SCALEX SCALEY 1", "SCALEY"), (MAGNIFY + ' "0.9"', '"0.9"'),
            (MAGNIFY + " (SCALEX)", "("), (MAGNIFY + ' (1 + "factor")', "("),
            (MAGNIFY + " 1 SCALEX 2 SCALEY 3", "SCALEX"), (MAGNIFY + " 1\nPROPERTY\nPROPERTY", "PROPERTY"),
            (MAGNIFY + " SCALEX 2 SCALEY 3 SCALEY 4", "SCALEY"), (MAGNIFY + " 1 2", "2"),
            (COUPLING + " Track", ""), (COUPLING + " Track BASE", ""),
            (COUPLING + " Track BASE BASE 2", "BASE"), (COUPLING + " BASE Track 2", "BASE"),
            (COUPLING + " Track 24 2", "24"), (COUPLING + " Track Via 1 extra", "extra"),
            (RESISTANCE + " 17 1", "17"), (RESISTANCE + " Track 2\n3", "3"),
            (RESISTANCE + ' Track "factor"', '"factor"'), (RESISTANCE + " Track 3 [ label = 4 ]", "["),
        ):
            with self.subTest(row=row):
                self.check(row, "validation.parse_error", site)

    def test_recovery(self):
        for bad in (MAGNIFY, MAGNIFY + " SCALEX 2\nSCALEY", MAGNIFY + " 1 PROPERTY PROPERTY",
                    COUPLING + " Track BASE", COUPLING + " Track Via 2 3", RESISTANCE + " Track 2 extra"):
            for kept in ("PROPERTY = COPY Track", "SCALEY { COPY Track }", "LAYER Keep 7",
                         "1 AND Gate", RESISTANCE + " Via 3"):
                for gap in (" ", "\n"):
                    with self.subTest(bad=bad, kept=kept, gap=gap):
                        src = bad + gap + kept
                        tree, ds = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                        error, following = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, following.source_text), (bad, kept))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            left, right = root["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(following).__name__, (len(bad + gap), len(src))))

    def test_dangling_qualifier(self):
        for row, site in ((RESISTANCE + " route::", "::"), (COUPLING + " Track other:", ":"),
                          (MAGNIFY + " SCALEX gain::", "::"), (RESISTANCE + " Track gain::", "::")):
            for tail in ("Keep = COPY Track", "Keep { COPY Track }"):
                with self.subTest(row=row, tail=tail):
                    src = row + "\n" + tail
                    self.check(src, "validation.parse_error", site)
                    tree, _ = parse_with_diagnostics(src)
                    error, kept = tree.statements
                    self.assertEqual((error.source_text, kept.source_text), (row, tail))
