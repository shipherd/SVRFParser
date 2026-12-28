"""Custom corner fields, density bounds and statement recovery."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


CUSTOM = "PEX CORNER CUSTOM"
OUTSIDE = "PEX DENSITY OUTSIDE"
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
SYNTAX = "validation.parse_error"


class PexCornerTests(CrossParserChecks):
    def test_wrapped_variations(self):
        src = ('pex corner custom\nColdMix "Hot Mix"\nreference\nRef::Lo "Ref Hi"\n'
               'variation\nLine::Width\nthickness delta +.25\n-3.5\n'
               'dielectric_constant\nprofile "Upper Film"\npercent\n-2 +1\n'
               'width delta 0 .5\nvariation "First Line" Via::B\n'
               'n1 delta 1 2 n2 percent 3 4\nrsh delta -5 -6 rho percent 7 8')
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, CUSTOM.split())
        self.assertEqual((node.start_offset, node.end_offset), (0, len(src)))
        cold, hot, reference, line, via = node.arguments
        self.assertIsInstance(cold, ast.TraceName)
        self.assertIsInstance(hot, ast.StringLiteral)
        self.assertEqual((cold.name, hot.value), ("ColdMix", "Hot Mix"))
        self.assertEqual(reference.kind, "REFERENCE")
        self.assertEqual(reference.source_text, 'reference\nRef::Lo "Ref Hi"')
        low, high = reference.arguments
        self.assertEqual((low.name, high.value), ("Ref::Lo", "Ref Hi"))
        self.assertEqual((line.kind, via.kind), ("VARIATION", "VARIATION"))
        wire, thickness, dielectric, width = line.arguments
        self.assertEqual(wire.name, "Line::Width")
        self.assertEqual(thickness.source_text, "thickness delta +.25\n-3.5")
        profile, percent = dielectric.arguments
        self.assertEqual((profile.kind, profile.arguments[0].value), ("PROFILE", "Upper Film"))
        self.assertEqual(percent.source_text, "percent\n-2 +1")
        first, second, *parameters = via.arguments
        self.assertEqual((first.value, second.name), ("First Line", "Via::B"))
        expected = [
            ("THICKNESS", "DELTA", [.25, -3.5]), ("DIELECTRIC_CONSTANT", "PERCENT", [-2, 1]),
            ("WIDTH", "DELTA", [0, .5]), ("N1", "DELTA", [1, 2]), ("N2", "PERCENT", [3, 4]),
            ("RSH", "DELTA", [-5, -6]), ("RHO", "PERCENT", [7, 8]),
        ]
        for field, want in zip([thickness, dielectric, width, *parameters], expected, strict=True):
            self.assertIsInstance(field, ast.GeometryOption)
            mode = field.arguments[-1]
            self.assertIsInstance(mode, ast.GeometryOption)
            self.assertEqual((field.kind, mode.kind, [v.value for v in mode.arguments]), want)
            for value in mode.arguments:
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual(float(src[value.start_offset:value.end_offset]), value.value)

    def test_qualified_and_quoted_option_words_are_names(self):
        src = (CUSTOM + ' Variation::Case "REFERENCE"\nREFERENCE RefA RefA\n'
               'VARIATION "WIDTH" DIELECTRIC_CONSTANT PROFILE Delta::Coat DELTA (-1) 2\n'
               'DIELECTRIC_CONSTANT PROFILE "PERCENT" PERCENT 1 2')
        self.check(src)
        tree, _ = self.trees(src)
        corner, quoted, _, variation = tree.statements[0].arguments
        self.assertEqual((corner.name, quoted.value), ("Variation::Case", "REFERENCE"))
        layer, a, b = variation.arguments
        self.assertEqual(layer.value, "WIDTH")
        self.assertEqual(a.arguments[0].arguments[0].name, "Delta::Coat")
        self.assertEqual(b.arguments[0].arguments[0].value, "PERCENT")

    def test_density_value(self):
        for spelling in ("+.125", "1", "-0.1", "0", "1.01"):
            with self.subTest(spelling=spelling):
                src = OUTSIDE.lower() + "\n" + spelling
                if 0 < float(spelling) <= 1:
                    self.check(src)
                else:
                    self.check(src, INVALID, spelling)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, OUTSIDE.split())
                value, = node.arguments
                self.assertIsInstance(value, ast.NumberLiteral)
                self.assertEqual((value.value, value.source_text), (float(spelling), spelling))

    def test_counts_are_per_corner_not_per_layer(self):
        src = (CUSTOM + " ColdMix HotMix REFERENCE BaseA\nVARIATION LineA LineB "
               "RHO DELTA 1 WIDTH PERCENT 3 4 5\nVARIATION LineC N2 DELTA 1 2")
        self.trees(src)
        self.check_diagnostics(src, [(SHAPE, "error", src.index(site), src.index(site) + len(site))
                                     for site in ("REFERENCE BaseA", "DELTA 1", "PERCENT 3 4 5")])
        src = CUSTOM + " ColdMix REFERENCE BaseA BaseB VARIATION LineA WIDTH DELTA 1"
        self.check(src, SHAPE, "REFERENCE BaseA BaseB")

    def test_name_diagnostics(self):
        for body in ('"" VARIATION LineA WIDTH DELTA 1', 'NewA REFERENCE "" VARIATION LineA N1 DELTA 1',
                     'NewA VARIATION "" RHO DELTA 1',
                     'NewA VARIATION LineA DIELECTRIC_CONSTANT PROFILE "" PERCENT 1'):
            with self.subTest(body=body):
                self.check(CUSTOM + " " + body, INVALID, '""')
        src = CUSTOM + ' "RefB" NewA REFERENCE RefA RefB VARIATION LineA WIDTH DELTA 1 2'
        self.check(src, INVALID, '"RefB"')

    def test_profile_warning(self):
        src = CUSTOM + " NewA VARIATION LineA WIDTH PROFILE Jacket DELTA -1"
        self.trees(src)
        self.check(src, SHAPE, "PROFILE Jacket", strict=False, severity="warning")
        self.check(src, SHAPE, "PROFILE Jacket")

    def test_following_statements(self):
        for statement in (CUSTOM + " NewA VARIATION LineA RSH DELTA 1", OUTSIDE + " .5"):
            for following in ("VARIATION = COPY Base", "WIDTH { COPY Base }", "Profile::New = COPY Base",
                              "Base AND Base", "1 AND Base", "WIDTH AND Base", "LAYOUT PRIMARY Chip", OUTSIDE + " .75"):
                with self.subTest(statement=statement, following=following):
                    src = "LAYER Base 1\nLAYER Width 2\n" + statement + "\n" + following
                    self.check(src)
                    tree, _ = self.trees(src)
                    node, kept = tree.statements[-2:]
                    self.assertEqual((node.source_text, kept.source_text), (statement, following))

    def test_missing_arguments(self):
        for command in (CUSTOM, OUTSIDE):
            self.check(command, "semantic.directive.missing_argument", command)
            self.trees(command)
        for tail in ("NewA", "NewA REFERENCE", "NewA VARIATION", "NewA VARIATION LineA",
                     "NewA VARIATION LineA RHO", "NewA VARIATION LineA RHO PROFILE",
                     "NewA VARIATION LineA RHO PERCENT"):
            with self.subTest(tail=tail):
                self.check(CUSTOM + " " + tail, SYNTAX, "")

    def assert_recovery(self, src, site, following):
        self.check(src, SYNTAX, site)
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(kept.source_text, following)
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_fields_keep_assignment_rule_and_infix(self):
        for prefix in (CUSTOM, CUSTOM + " NewA REFERENCE", CUSTOM + " NewA VARIATION LineA RHO DELTA", OUTSIDE):
            for sep, following in ((" ", "VARIATION = COPY Base"), ("\n", "WIDTH { COPY Base }"),
                                   ("\n", "1 AND Base"), (" ", "LAYOUT PRIMARY Chip")):
                with self.subTest(prefix=prefix, following=following):
                    self.assert_recovery(prefix + sep + following, following.split()[0], following)

    def test_bad_clauses_and_extra_fields(self):
        variation = CUSTOM + " NewA VARIATION LineA "
        cases = (
            (CUSTOM + " VARIATION LineA RHO DELTA 2", "VARIATION"),
            (CUSTOM + " NewA REFERENCE RefA\nREFERENCE RefB\nVARIATION LineA RHO DELTA 2", "REFERENCE"),
            (CUSTOM + " NewA VARIATION WIDTH DELTA 2", "WIDTH"),
            (variation + "LineB LineC WIDTH PERCENT 1", "LineC"),
            (variation + "BadParam DELTA 2", "DELTA"),
            (variation + "WIDTH PROFILE Skin PROFILE Core DELTA 1", "PROFILE"),
            (variation + "WIDTH DELTA heavy", "heavy"),
            (variation + "RSH DELTA 1\nPERCENT 4", "PERCENT"),
            (variation + "N2 DELTA 1\nREFERENCE RefA", "REFERENCE"),
            (variation + "RHO PERCENT 1 extra", "extra"),
            (variation + "WIDTH DELTA [ Inside = 2 ]", "["),
            (OUTSIDE + ' "0.5"', '"0.5"'), (OUTSIDE + " .5 .6", ".6"),
            (OUTSIDE + " .5 extra", "extra"), (OUTSIDE + " .5 + .2", "+"),
        )
        for statement, site in cases:
            with self.subTest(statement=statement):
                following = "Kept = COPY Base"
                self.assert_recovery(statement + "\n" + following, site, following)

    def test_unfinished_qualifier(self):
        for suffix in ("NewA::", "NewA VARIATION LineA WIDTH PROFILE Coating:"):
            with self.subTest(suffix=suffix):
                self.check(CUSTOM + " " + suffix, SYNTAX, suffix.split()[-1].rstrip(":"))
