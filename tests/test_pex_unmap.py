"""Physical layer lists, boundaries and diagnostics for PEX UNMAP."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_unmap
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX UNMAP"
UNDEFINED = "semantic.reference.undefined"


class PexUnmapTests(CrossParserChecks):
    def test_located_layer_list(self):
        fields = (
            ("rOuTeLo", ast.LayerRef("ROUTELO")),
            ('"Pad/A 1"', ast.StringLiteral("Pad/A 1")),
            ('Lib::"Via A"', ast.LayerRef("LIB::Via A")),
            ("pEx::Metal", ast.LayerRef("PEX::METAL")),
            ("Deck:09", ast.LayerRef("DECK:09")),
        )
        for gap in (" ", " // wrapped\r\n  "):
            body = gap.join(["pEx", "UnMap", *(raw for raw, _ in fields)])
            src = "  " + body + " // end"
            tree, _ = self.trees(src)
            node, = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
            for (role, layer), (raw, want) in zip(pex_unmap.fields(node), fields, strict=True):
                self.assertEqual(role, "layer")
                self.assertTrue(layer.structurally_equal(want))
                self.assertEqual(layer.source_text, raw)
                self.assertEqual((layer.start_offset, layer.end_offset), (src.index(raw), src.index(raw)+len(raw)))
            formatted = HEAD + " " + " ".join(raw for raw, _ in fields)
            self.assertEqual(SvrfPrinter().emit(tree).strip(), formatted)
            if os.getenv("SVRF_NATIVE_EXE"):
                self.assertEqual(self.native(src, "--strict", "--format").decode().strip(), formatted)

    def test_original_derived_and_forward_layer_references(self):
        src = ('PEX UNMAP BlendA "RouteLo" ns::WireHi\n'
               'LAYER RouteLo 21\nLAYER ns::WireHi 22\nBlendA = COPY RouteLo\n'
               'PEX UNMAP routeLo')
        tree, _ = self.trees(src)
        self.assertEqual([len(tree.statements[i].arguments) for i in (0, -1)], [3, 1])
        self.check(src)
        for field in ("GhostA", '"Ghost B"', "ns::GhostC"):
            src = "LAYER RouteLo 21\n" + HEAD + " RouteLo " + field
            self.check(src, UNDEFINED, field, strict=False, severity="warning")
            self.check(src, UNDEFINED, field)
        self.check('LAYER RouteLo 21\nPEX UNMAP RouteLo ""', "semantic.directive.invalid_value", '""')

    def test_map_keywords_do_not_change_layer_roles(self):
        src = 'PEX UNMAP Short Required "PHOTONIC" Map::Via'
        tree, _ = self.trees(src)
        node, = tree.statements
        expected = (ast.LayerRef("SHORT"), ast.LayerRef("REQUIRED"),
                    ast.StringLiteral("PHOTONIC"), ast.LayerRef("MAP::VIA"))
        for (role, arg), want, raw in zip(pex_unmap.fields(node), expected, src.split()[2:], strict=True):
            self.assertEqual(role, "layer")
            self.assertTrue(arg.structurally_equal(want))
            self.assertEqual(arg.source_text, raw)
            self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))
        self.check("LAYER RouteLo 21\nPEX UNMAP RouteLo\nPEX MAP REQUIRED RouteLo",
                   "semantic.pex.required_mapping", "RouteLo")

    def test_false_command_prefixes(self):
        for tail in ("UnMap = COPY A", "UnMap::X = COPY A", "UnMap { COPY A }"):
            with self.subTest(tail=tail):
                tree, _ = self.trees("PEX " + tail)
                prefix, kept = tree.statements
                self.assertEqual((prefix.keywords, prefix.source_text), (["PEX"], "PEX"))
                self.assertEqual(kept.source_text, tail)
        for tail in ("UNMAPPED WireA", "UNMAP::WireA", '"UNMAP" WireA'):
            with self.subTest(tail=tail):
                tree, _ = self.trees("PEX " + tail)
                node, = tree.statements
                self.assertEqual(node.keywords, ["PEX"])

    def test_adjacent_statements(self):
        for body in ("PEX UNMAP WireLo", 'PEX UNMAP "WireLo" Lib::WireHi'):
            for tail in ("NextA = COPY WireLo", "Next::Item = COPY WireLo", "Unmap { COPY WireLo }",
                         "COPY WireLo", "AND WireLo WireHi", "WireLo AND WireHi", "(WireLo) AND WireHi",
                         "LAYER WireHi 17", "PEX MAP Fine WireLo(3)", "PEX UNMAP WireHi"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(body + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (body, tail))

    def test_bad_fields(self):
        for suffix, site in (
            ("", ""), (" 19", "19"), (" WireLo\n 2.5", "2.5"), (" WireLo, WireHi", ","),
            (" WireLo + WireHi", "+"), (" (WireLo)", "("), (" WireLo(1)", "("),
            (" WireLo(MaskA)", "("), (" WireLo(PHOTONIC)", "("), (" WireLo::", "::"),
            (" WireLo [ Temp = 2 ]", "["), (' "Open', '"Open'), (" Wire?", "Wire?"),
        ):
            with self.subTest(suffix=suffix):
                self.check(HEAD + suffix, "validation.parse_error", site)

    def test_recovery_keeps_next_statement(self):
        for suffix in ("", " WireLo(2)", " WireLo\n 17", " WireLo\n Bad::", " WireLo [ Temp = 2 ]"):
            body = HEAD + suffix
            for tail in ("OutA = COPY WireLo", "MarkA { COPY WireLo }", "WireLo AND WireHi",
                         "LAYER NextA 19", "PEX UNMAP WireHi"):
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
