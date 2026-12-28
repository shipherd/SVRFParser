"""PEX MAP operands, selector identity and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_layer_map
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX MAP"
CONFLICT = "semantic.pex.map_conflict"
SYNTAX = "validation.parse_error"


class PexLayerMapTests(CrossParserChecks):
    def test_located_fields_and_roles(self):
        fields = [
            ("sHorT", ast.GeometryOption("SHORT", []), "literal"),
            ('Lib::"Cal A"', ast.TraceName('Lib::"Cal A"'), "literal"),
            ('Pkg::"Wire A"', ast.LayerRef("PKG::Wire A"), "layer"),
            ("(pHoToNiC)", ast.PercGroup([ast.GeometryOption("PHOTONIC", [])]), "literal"),
            ('"Via B"', ast.StringLiteral("Via B"), "layer"),
            ("(Mask::Tone)", ast.PercGroup([ast.TraceName("Mask::Tone")]), "literal"),
            ("deck:9", ast.LayerRef("DECK:9"), "layer"),
            ("(3)", ast.PercGroup([ast.NumberLiteral(3)]), "literal"),
        ]
        for gap in (" ", " // wrapped\r\n "):
            body = gap.join(["pEx", "Map", *(raw for raw, _, _ in fields)])
            src = "  " + body + " // end"
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
            for (role, arg), (raw, expected, want) in zip(pex_layer_map.fields(node), fields, strict=True):
                self.assertEqual(role, want)
                self.assertTrue(arg.structurally_equal(expected))
                self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))
                if isinstance(arg, ast.PercGroup):
                    item, = arg.items
                    self.assertEqual((item.start_offset, item.end_offset), (arg.start_offset+1, arg.end_offset-1))

    def test_keyword_lookalikes(self):
        for raw in ('"SHORT"', '"REQUIRED"', '"Cal/Layer"', "short::Style", "required:9"):
            with self.subTest(raw=raw):
                src = HEAD + " " + raw + ' Short::Wire ("PHOTONIC")'
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, HEAD.split())
                model, layer, group = node.arguments
                if raw.startswith('"'):
                    self.assertIsInstance(model, ast.StringLiteral)
                    self.assertEqual(model.value, raw[1:-1])
                else:
                    self.assertIsInstance(model, ast.TraceName)
                    self.assertEqual(model.name, raw)
                self.assertIsInstance(layer, ast.LayerRef)
                self.assertEqual(layer.name, "SHORT::WIRE")
                item, = group.items
                self.assertIsInstance(item, ast.StringLiteral)
                self.assertEqual(item.value, "PHOTONIC")
        tree, _ = self.trees("PEX MAP REQUIRED WireA")
        self.assertEqual(tree.statements[0].keywords, ["PEX", "MAP", "REQUIRED"])

    def test_map_definition_is_not_a_command_suffix(self):
        for tail in ("Map = COPY WireA", "Map::OutputA = COPY WireA", "Map { COPY WireA }"):
            with self.subTest(tail=tail):
                tree, _ = self.trees("PEX " + tail)
                prefix, kept = tree.statements
                self.assertEqual((prefix.keywords, prefix.source_text), (["PEX"], "PEX"))
                self.assertEqual(kept.source_text, tail)

    def test_conflicts_only_between_distinct_models_for_one_physical_selector(self):
        first = HEAD + ' Fine WireA WireB(ToneA) "Wire C"(2)'
        self.check(first + "\n" + HEAD + " fine WireA WireD")
        self.check(first + "\n" + HEAD + ' Rough WireB WireB(ToneB) "Wire C"(3)')
        for tail, site in (('"wirea"', '"wirea"'), ("WireA(PHOTONIC)", "WireA"),
                           ("wireb(tonea)", "wireb"), ('"Wire C"(2)', '"Wire C"')):
            with self.subTest(tail=tail):
                src = first + "\n" + HEAD + " SHORT Rough " + tail
                self.trees(src)
                self.check(src, CONFLICT, site, strict=False)
        second = HEAD + " Rough WireA"
        self.check("#IFDEF ModeA\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        self.check("#IFDEF ModeA\n" + first + "\n" + second + "\n#ENDIF", CONFLICT, "WireA")

    def test_required_uses_physical_layers_not_selectors(self):
        prefix = ("LAYER WireA 21\nLAYER WireB 22\nLAYER MaskA 23\nLAYER Fine 24\n"
                  'PEX MAP SHORT Fine WireA(MaskA) "WireB"(PHOTONIC)\n')
        self.check(prefix + "PEX MAP REQUIRED WireA\nPEX MAP REQUIRED WireB")
        for name in ("Fine", "MaskA"):
            self.check(prefix + "PEX MAP REQUIRED " + name, "semantic.pex.required_mapping", name)

    def test_adjacent_statements(self):
        for body in ("PEX MAP Fine WireA", "PEX MAP SHORT Fine WireA(MaskA) WireB(2)"):
            for tail in ("Short = COPY WireA", "Next::Item = COPY WireA", "Short { COPY WireA }",
                         "WireA AND WireB", "(WireA) AND WireB", "LAYER NextA 17",
                         "PEX MAP Rough WireC", "PEX MAP REQUIRED WireA", "PEX DEF MAP Pad WireA"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, tail))

    def test_invalid_operands(self):
        for body in (' "" WireA', ' Fine ""', ' Fine WireA("")'):
            self.check(HEAD + body, "semantic.directive.invalid_value", '""')
        for body, site in (
            ("", ""), (" SHORT", ""), (" Fine", ""), (" SHORT Fine", ""),
            (" SHORT SHORT Fine WireA", "SHORT"), (" Fine WireA SHORT", "SHORT"),
            (" 71 WireA", "71"), (" Fine 71", "71"), (" Fine WireA,WireB", ","),
            (" Fine (MaskA)", "("), (" Fine WireA()", ")"), (" Fine WireA(MaskA", ""),
            (" Fine WireA(MaskA MaskB)", "MaskB"), (" Fine WireA(1.5)", "1.5"),
            (" Fine WireA(2)(3)", "("), (" Fine WireA + WireB", "+"),
            (" Fine WireA [ tmp = 12 ]", "["), (" Fine WireA::", "::"),
        ):
            with self.subTest(body=body):
                self.check(HEAD + body, SYNTAX, site)

    def test_recovery_keeps_next_statement(self):
        for suffix in ("", " SHORT Fine", " Fine WireA(", " Fine WireA(ToneA", " Fine WireA[ x = 4 ]",
                       " Fine WireA\n  27", " Fine WireA\n  Route::"):
            body = HEAD + suffix
            for tail in ("Short = COPY WireA", "NextA { COPY WireA }", "WireA AND WireB",
                         "LAYER NextA 19", "PEX MAP Rough WireB"):
                with self.subTest(body=body, tail=tail):
                    src = body + "\n" + tail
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
        self.check(HEAD + " REQUIRED = COPY WireA", SYNTAX, "REQUIRED")
