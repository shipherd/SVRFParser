"""Typed conductor and via selectors, marker export and statement recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


FRACTURE = "PEX FRACTURE_2D"
IGNORE = "PEX IGNORE RESISTANCE MARKER"
LAYERS = "LAYER TrackA 91\nLAYER WindowA 92\nLAYER WindowB 93\n"
EXPORT = "LVS DB LAYER WindowA\n"


class PexFracture2DTests(CrossParserChecks):
    def test_located_names_and_selectors(self):
        cases = (
            (FRACTURE, [('pex::Track', ast.LayerRef("PEX::TRACK")),
                        ('layer::"High Zone"', ast.LayerRef("LAYER::High Zone"))]),
            (IGNORE, [('via::Road', ast.LayerRef("VIA::ROAD")),
                      ('"VIA"', ast.StringLiteral("VIA")),
                      ('via lib:1 "Low Sheet" vianame Via::Cap',
                       ast.GeometryOption("VIA", [ast.LayerRef("LIB:1"), ast.StringLiteral("Low Sheet"),
                                                  ast.GeometryOption("VIANAME", [ast.TraceName("Via::Cap")])])),
                      ('VIA RouteP RouteQ', ast.GeometryOption("VIA", [ast.LayerRef("ROUTEP"), ast.LayerRef("ROUTEQ")])),
                      ('"Outer Band"', ast.StringLiteral("Outer Band"))]),
            (IGNORE, [('vianame "Old Via"', ast.GeometryOption("VIANAME", [ast.StringLiteral("Old Via")])),
                      ('VIANAME NextVia', ast.GeometryOption("VIANAME", [ast.TraceName("NextVia")])),
                      ('vianame::Tag', ast.LayerRef("VIANAME::TAG"))]),
        )
        for command, fields in cases:
            with self.subTest(command=command, fields=fields):
                body = command.lower().replace(" ", "\n  ") + "\n " + " // wrap\n ".join(s for s, _ in fields)
                src = "  " + body + "\nLAYER NextA 75"
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertEqual(node.keywords, command.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                self.assertEqual(following.name, "NEXTA")
                for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(expected))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))

    def test_nested_and_standalone_vianame(self):
        src = (IGNORE + " VIA \nRouteA RouteB\nVIANAME\npkg::Drop\n"
               "VIANAME HoleC VIANAME HoleD\nWindowA")
        tree, _ = self.trees(src)
        pair, second, third, marker = tree.statements[0].arguments
        self.assertEqual(pair.source_text, "VIA \nRouteA RouteB\nVIANAME\npkg::Drop")
        self.assertEqual(pair.arguments[2].source_text, "VIANAME\npkg::Drop")
        self.assertEqual(pair.arguments[2].arguments[0].name, "pkg::Drop")
        self.assertEqual([a.kind for a in (second, third)], ["VIANAME", "VIANAME"])
        self.assertEqual(marker.name, "WINDOWA")

    def test_next_statement(self):
        for body in (FRACTURE + " TrackA WindowA", IGNORE + " TrackA TrackB WindowA",
                     IGNORE + " VIA LowA HighA VIANAME HoleA WindowA"):
            for tail in (" VIA = COPY TrackA", " VIANAME { COPY TrackA }", " NextA::Slot = COPY TrackA",
                         "\nTrackA AND TrackB", "\n(TrackA AND TrackB) INTERACT ZoneA",
                         "\nCOPY TrackA", " LAYER TrackB 94", "\n" + FRACTURE + " T W"):
                with self.subTest(body=body, tail=tail):
                    tree, _ = self.trees(body + tail)
                    node, following = tree.statements
                    self.assertEqual(node.source_text, body)
                    self.assertEqual(following.source_text, tail.strip())

    def check_recovery(self, prefix, site, tail):
        src = prefix + tail
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual(kept.source_text, tail.strip())
        self.assertEqual(kept.start_offset, len(src) - len(tail.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_operands(self):
        for prefix in (FRACTURE, FRACTURE + " TrackA", IGNORE, IGNORE + " WindowA",
                       IGNORE + " VIA", IGNORE + " VIA LowA", IGNORE + " VIA LowA HighA",
                       IGNORE + " VIANAME", IGNORE + " VIA LowA HighA\nVIANAME HoleA"):
            self.check(prefix, "validation.parse_error")
            for site, tail in (("NextA", " NextA = COPY X"), ("NextA", "\nNextA { COPY X }"),
                               ("LAYER", "\nLAYER NextA 71"), ("LeftA", "\nLeftA AND RightA")):
                with self.subTest(prefix=prefix, tail=tail):
                    self.check_recovery(prefix, site, tail)

    def test_invalid_and_extra_fields(self):
        for body, site in (
            (FRACTURE + " RouteA\n WindowA Extra", "Extra"),
            (FRACTURE + " RouteA\n 13", "13"),
            (FRACTURE + " RouteA\n (WindowA)", "("),
            (FRACTURE + " RouteA WindowA [ Fake = 3\n FakeB = 4 ]", "["),
            (FRACTURE + " RouteA ns::", "::"),
            (IGNORE + " RouteA, RouteB Tag", ","),
            (IGNORE + " VIA LowA\nVIANAME Vx Tag", "VIANAME"),
            (IGNORE + " VIA LowA HighA\nVIANAME 12 Tag", "12"),
            (IGNORE + " VIA LowA HighA Tag\n Excess", "Excess"),
            (IGNORE + " VIANAME HoleA\nVIA LowA HighA Tag", "VIA"),
            (IGNORE + " VIA LowA HighA VIANAME pkg::", "::"),
        ):
            with self.subTest(body=body):
                self.check_recovery(body, site, "\nNextA = COPY X")
        self.check_recovery(IGNORE + " VIA LowA HighA Tag Extra", "Extra", " NextA = COPY X")

    def test_calibration_and_local_layers(self):
        for selectors in ("FoundryA FoundryB", "VIA FoundryA FoundryB", "VIANAME pkg::Drop",
                          "FoundryA VIA OtherA OtherB VIANAME HoleC VIA OtherB OtherC"):
            with self.subTest(selectors=selectors):
                src = IGNORE + " " + selectors + ' "windowA"\n' + LAYERS + EXPORT
                self.trees(src)
                self.check(src)
        self.check(FRACTURE + " TrackA WindowA\n" + LAYERS)
        self.check(LAYERS + FRACTURE + " AbsentA WindowA", "semantic.reference.undefined", "AbsentA")
        self.check(LAYERS + FRACTURE + " TrackA AbsentB", "semantic.reference.undefined", "AbsentB")
        for body in (FRACTURE + ' "" WindowA', FRACTURE + ' TrackA ""', IGNORE + ' "" WindowA',
                     IGNORE + ' FoundryA ""', IGNORE + ' VIA LowA "" WindowA',
                     IGNORE + ' VIA LowA HighA VIANAME "" WindowA'):
            self.check(LAYERS + EXPORT + body, "semantic.directive.invalid_value", '""')

    def test_polygon_layers(self):
        src = LAYERS + "EdgesA = ANGLE TrackA == 45\nLVS DB LAYER EdgesA\n"
        for body in (FRACTURE + " EdgesA WindowA", FRACTURE + " TrackA EdgesA", IGNORE + " TrackA EdgesA"):
            self.check(src + body, "semantic.pex.polygon", "EdgesA")

    def test_marker_export(self):
        use = IGNORE + " FoundryA WindowA"
        self.check(LAYERS + use, "semantic.pex.marker_layer", "WindowA", strict=False)
        self.check(LAYERS + "LVS DB CONNECTIVITY LAYER WindowA\n" + use, "semantic.pex.marker_layer", "WindowA")
        self.check(LAYERS + "#IFDEF ChoiceA\n" + EXPORT + "#ENDIF\n" + use, "semantic.pex.marker_layer",
                   "WindowA", strict=False, severity="warning")
        self.check(LAYERS + use + "\n#IFDEF ChoiceA\n" + EXPORT + "#ELSE\n" + EXPORT + "#ENDIF")

    def test_repeated_conductor(self):
        first = FRACTURE + " TrackA WindowA\n"
        second = FRACTURE + ' "trackA" WindowB'
        self.check(LAYERS + first + second, "semantic.pex.duplicate_fracture", '"trackA"',
                   strict=False, severity="warning")
        self.check(LAYERS + first + second, "semantic.pex.duplicate_fracture", '"trackA"')
        self.check(LAYERS + "#IFDEF ChoiceA\n" + first + "#ELSE\n" + second + "\n#ENDIF")
        self.check(LAYERS + first + FRACTURE + " WindowB WindowA")
