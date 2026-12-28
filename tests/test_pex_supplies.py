"""Supply roles, list boundaries, configuration and inductance interactions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_supplies
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


GROUND = "PEX GROUND"
POWER = "PEX POWER"
LAYERS = "PEX GROUND LAYER"
INPUTS = 'SOURCE PATH "CircuitA"\nSOURCE PRIMARY ChipA'
PAIR = "PEX INDUCTANCE DIFFERENTIAL PAIR"
SYNTAX = "validation.parse_error"
CONFLICT = "semantic.pex.inductance_supply"


class PexSupplies(CrossParserChecks):
    def test_net_fields(self):
        for title in (GROUND, POWER):
            for mode, names in (
                ("", ("RailMix", "0007", "0", "7e03", 'Block::"Bit 3"', "Tile:9")),
                ("lAyOut", ("?Port?X", "Low??", "??", "?", "007?5", "Lib::?Tap?", '"Top/Node?"')),
                ("sOurCe", ("Primary::Lead", "Source::Foo", "Layout:7", '"LAYOUT"', '"Pad Z"')),
                ("", ('"SOURCE"', "'LAYER'", "Layer::Tap", "group::power", "Tail?2?Z")),
            ):
                for gap in (" ", " // wrap\r\n  ", " /* split */ "):
                    with self.subTest(title=title, mode=mode, gap=gap, names=names):
                        fields = ((mode,) if mode else ()) + names
                        body = gap.join((*title.lower().split(), *fields))
                        src = "  " + body + " // tail"
                        tree, _ = self.trees(src)
                        self.check(src + ("\n" + INPUTS if mode.upper() == "SOURCE" else ""))
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (title.split(), body))
                        self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                        self.assertEqual(list(pex_supplies.fields(node)), [("literal", a) for a in node.arguments])
                        start = 2 + len(gap.join(title.split()))
                        for arg, raw in zip(node.arguments, fields, strict=True):
                            start += len(gap)
                            self.assertEqual((arg.start_offset, arg.end_offset), (start, start+len(raw)))
                            self.assertEqual(arg.source_text, raw)
                            if raw == mode:
                                self.assertIsInstance(arg, ast.GeometryOption)
                                self.assertEqual((arg.kind, arg.arguments), (mode.upper(), []))
                            elif raw[0] in "\"'":
                                self.assertIsInstance(arg, ast.StringLiteral)
                                self.assertEqual(arg.value, raw[1:-1])
                            else:
                                self.assertIsInstance(arg, ast.TraceName)
                                self.assertEqual(arg.name, raw)
                            start += len(raw)

    def test_ground_layer_fields(self):
        for fields in (
            (("sTrAy", ast.GeometryOption("STRAY", [])), ("mixedWell", ast.LayerRef("MIXEDWELL")),
             ('"Region Z"', ast.StringLiteral("Region Z")), ('lib::"Well B"', ast.LayerRef("LIB::Well B"))),
            (("Stray::Tile", ast.LayerRef("STRAY::TILE")), ('"STRAY"', ast.StringLiteral("STRAY")),
             ("Layer:8", ast.LayerRef("LAYER:8"))),
        ):
            body = "pEx /* head */ gRoUnd\nLaYer " + " // more\n  ".join(raw for raw, _ in fields)
            src = "  " + body + " // tail"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertEqual((node.keywords, node.source_text), (LAYERS.split(), body))
            self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
            annotations = annotate_expression_contexts(tree)
            for (role, arg), (raw, expected) in zip(pex_supplies.fields(node), fields, strict=True):
                self.assertTrue(arg.structurally_equal(expected))
                self.assertEqual(arg.source_text, raw)
                self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                if isinstance(expected, ast.GeometryOption):
                    self.assertEqual(role, "literal")
                else:
                    self.assertEqual((role, annotations.semantic_context_for(arg)), ("layer", "layer"))

    def test_statement_boundaries(self):
        for row in (GROUND + " Layer::Line", POWER + " LAYOUT 007", LAYERS + " STRAY WellA WellB"):
            for following in ("SOURCE PRIMARY ChipA", "LAYOUT PATH FileA", "LAYER Kept 6", GROUND + " Other",
                              "Layout = COPY 1", "STRAY { COPY 3 }", "Source::Next = COPY 1",
                              "1 AND 2", "(1) AND 2", "AND 1 2", "LeftA AND COPY 1"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        tree, _ = self.trees(row + gap + following)
                        self.assertEqual([s.source_text for s in tree.statements], [row, following])

    def test_required_names_and_malformed_fields(self):
        for row in (POWER, GROUND, GROUND + " LAYOUT", POWER + " SOURCE", LAYERS, LAYERS + " STRAY"):
            self.check(row, SYNTAX)
        for row, site in (
            (GROUND + " LAYOUT SOURCE RailA", "SOURCE"), (POWER + " SOURCE source NetB", "source"),
            (POWER + " RailA LAYOUT RailB", "LAYOUT"), (GROUND + " A1\nSOURCE B2", "SOURCE"),
            (LAYERS + " STRAY stray RingA", "stray"), (LAYERS + " RingA STRAY", "STRAY"),
            (LAYERS + " 18", "18"), (LAYERS + " Tile::Well?", "Well?"), (LAYERS + " ?Well", "?"),
            (POWER + " RailA, RailB", ","), (GROUND + " X/Y", "/"), (POWER + " NetA * 8", "*"),
            (GROUND + " 3 + 4", "+"), (POWER + ' "Open', '"Open'), (LAYERS + ' Lib::"Open', '"Open'),
        ):
            with self.subTest(row=row):
                self.check(row, SYNTAX, site)

    def test_recovery_keeps_following_statement(self):
        for body, following, site in (
            (GROUND, "Layer = COPY 1", "Layer"), (POWER, "SOURCE PRIMARY ChipA", "SOURCE"),
            (LAYERS, "STRAY { COPY 1 }", "STRAY"), (LAYERS + " STRAY", "1 AND 2", "1"),
            (POWER + " LAYOUT", "Source::Next = COPY 1", "Source"),
            (GROUND + " LineA\nLAYOUT LineB", "Keep = COPY 1", "LAYOUT"),
            (LAYERS + " STRAY Lib::", "Keep = COPY 1", "::"),
            (POWER + " ?Tap:", "LAYER Keep 7", ":"),
            (GROUND + " Bus [ Inner = 3 ]", "Keep = COPY 1", "["),
            (LAYERS + " A1 STRAY B2", POWER + " RailA", "STRAY"),
        ):
            for gap in (" ", "\n"):
                with self.subTest(body=body, gap=gap):
                    src = body + gap + following
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, following))
                    self.check(src, SYNTAX, site)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(body))),
                                          (type(kept).__name__, (len(body+gap), len(src)))])

    def test_validation(self):
        for row in (POWER + ' ""', GROUND + ' LAYOUT PadA ""', LAYERS + ' STRAY ""'):
            self.check(row, "semantic.directive.invalid_value", '""')
        declarations = "LAYER BaseA 53\nWellA = COPY BaseA\n"
        self.check(declarations + LAYERS + ' STRAY "BaseA" WellA')
        for raw in ('"OtherA"', "Lib::OtherA"):
            self.check(declarations + LAYERS + " WellA " + raw, "semantic.reference.undefined", raw)
        self.check(declarations + "SideA = ANGLE BaseA == 90\n" + LAYERS + " SideA",
                   "semantic.pex.polygon", "SideA")

    def test_source_configuration(self):
        for title in (POWER, GROUND):
            row = title + " sOurCe RailZ"
            self.check(row + "\n" + INPUTS)
            for prefix in ("", "SOURCE PATH InputA\n", "SOURCE PRIMARY ChipA\n",
                           'SOURCE PATH InputA\nSOURCE PRIMARY ""\n',
                           "SOURCE PATH InputA\nSOURCE PRIMARY INCLUDE NameFile\n"):
                self.check(prefix + row, "semantic.pex.supply_source", "sOurCe")
            self.check("#IFDEF Active\n" + INPUTS + "\n#ENDIF\n" + row,
                       "semantic.pex.supply_source", "sOurCe", strict=False, severity="warning")
            self.check("#IFDEF Active\n" + row + "\n" + INPUTS + "\n#ENDIF")

    def test_ground_capacitance(self):
        layers = "LAYER WellA 54\nLAYER TrackA 55\n"
        row = LAYERS + ' STRAY "wellA"'
        for cap in ("CAPACITANCE INTRINSIC WellA", "CAPACITANCE CROSSOVER WellA TrackA",
                    "CAPACITANCE INTRINSIC TrackA INSIDE OF WellA"):
            self.check(layers + row + "\n" + cap, "semantic.pex.ground_capacitance", '"wellA"')
            self.check(layers + "#IFDEF UseA\n" + cap + "\n#ELSE\n" + row + "\n#ENDIF")
            self.check(layers + "#IFDEF UseA\n" + cap + "\n#ENDIF\n" + row,
                       "semantic.pex.ground_capacitance", '"wellA"', strict=False, severity="warning")

    def test_differential_supply_domains(self):
        for supply, pair, site in (
            ('PEX GROUND "SOURCE"', '"source" Other', '"source"'),
            ('PEX POWER "LAYER"', 'LineA "layer"', '"layer"'),
            ("PEX POWER LAYOUT 007", "007 Other", "007"),
            ("PEX GROUND Layer::Sig", "layer::sig LineA", "layer::sig"),
            ("PEX POWER Ra?l?", "Ral Other", "Ral"),
            ('PEX GROUND "Ra??l?"', "RailLong Other", "RailLong"),
            ("PEX POWER SOURCE ?Amp", "SOURCENAMES PreAmp Other", "PreAmp"),
        ):
            with self.subTest(supply=supply, pair=pair):
                src = INPUTS + "\n" + supply + "\n" + PAIR + " " + pair
                self.trees(src)
                self.check(src, CONFLICT, site)
        row = PAIR + " NetLeft 007"
        self.check(INPUTS + "\n" + row + "\nPEX POWER SOURCE NetLeft")
        self.check("LAYER NetLeft 71\n" + row + "\n" + LAYERS + " NetLeft")
        self.check(row + "\nPEX GROUND 7")
        branch = "#IFDEF UseA\nPEX GROUND Net?\n"
        self.check(branch + "#ENDIF\n" + row, CONFLICT, "NetLeft", strict=False, severity="warning")
        self.check(branch + "#ELSE\nPEX POWER netleft\n#ENDIF\n" + row, CONFLICT, "NetLeft")
