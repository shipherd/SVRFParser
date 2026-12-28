"""PEX DEF PORT MAP operands, recovery and configuration-aware uniqueness."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_port_map
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX DEF PORT MAP"
LAYERS = "LAYER FoilA 37\nLAYER FoilB 38\n"
PIN_DUP = "semantic.pex.duplicate_def_pin"
LAYER_DUP = "semantic.pex.duplicate_svrf_layer"


class PexPortMapTests(CrossParserChecks):
    def test_located_operands(self):
        for pin, layer, want_pin, want_layer in (
            ("sEnseP", "foilA", ast.TraceName("sEnseP"), ast.LayerRef("FOILA")),
            ('"Pad [3]"', '"Foil A"', ast.StringLiteral("Pad [3]"), ast.StringLiteral("Foil A")),
            ('PEX::"Wire In"', 'layer::"Route X"', ast.TraceName('PEX::"Wire In"'), ast.LayerRef("LAYER::Route X")),
            ("pkg:5::tapA", "pex:9", ast.TraceName("pkg:5::tapA"), ast.LayerRef("PEX:9")),
        ):
            with self.subTest(pin=pin, layer=layer):
                body = " // wrap\r\n ".join(("pEx", "def", "Port", "map", pin, layer))
                src = "  " + body + " // end"
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual(node.source_text, body)
                self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                contexts = annotate_expression_contexts(tree)
                expected = (("literal", pin, want_pin), ("layer", layer, want_layer))
                for line, ((role, arg), (want, raw, value)) in enumerate(
                        zip(pex_port_map.fields(node), expected, strict=True), 5):
                    self.assertEqual(role, want)
                    self.assertTrue(arg.structurally_equal(value))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))
                    self.assertEqual((arg.line, arg.col, arg.end_line, arg.end_col), (line, 2, line, 2+len(raw)))
                    if not isinstance(arg, ast.TraceName):
                        self.assertEqual(contexts.semantic_context_for(arg), want)

    def test_statement_boundaries(self):
        body = HEAD + " PadX FoilA"
        for tail in ("NextA = COPY 1", "PEX::Def = COPY 2", "NextB { COPY 1 }", "FoilA AND FoilB",
                     "(FoilA) AND FoilB", "AND FoilA FoilB", "COPY 2", "LAYER FoilB 38",
                     "PORT LAYER TEXT FoilB", "PEX DEF MAP PadX FoilA", HEAD + " PadY FoilB"):
            for gap in (" ", " // next\n"):
                with self.subTest(tail=tail, gap=gap):
                    tree, _ = self.trees(body + gap + tail)
                    self.assertEqual([n.source_text for n in tree.statements], [body, tail])

    def check_recovery(self, body, site, tail):
        src = body + tail
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (body, tail.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
            self.assertEqual((right["type"], offsets(right)),
                             (type(kept).__name__, (len(src)-len(tail.strip()), len(src))))

    def test_required_names_keep_next_statement(self):
        for body in (HEAD, HEAD + " PadX"):
            self.check(body, "validation.parse_error")
            for site, tail in (("NextA", " NextA = COPY 1"), ("CheckA", "\nCheckA { COPY 1 }"),
                               ("FoilA", "\nFoilA AND FoilB"), ("LAYER", "\nLAYER FoilA 37"),
                               ("EXTERNAL", " EXTERNAL FoilA < 2"),
                               ("PEX", "\n" + HEAD + " PadY FoilB")):
                with self.subTest(body=body, tail=tail):
                    self.check_recovery(body, site, tail)

    def test_invalid_fields(self):
        for suffix, site in (("8 FoilA", "8"), ("PadX 17", "17"), ("PadX (FoilA)", "("),
                             ("pkg::", "::"), ("PadX pkg:", ":"), ("PadX FoilA Other", "Other"),
                             ("PadX FoilA\n 45", "45"), ("PadX FoilA + FoilB", "+"), ("PadX,FoilA", ","),
                             ("PadX [ TmpA = 1\n TmpB = 2 ]", "[")):
            with self.subTest(suffix=suffix):
                self.check_recovery(HEAD + " " + suffix, site, "\nKeep = COPY 1")
        self.check_recovery(HEAD + " PadX pkg::", "::", " Keep = COPY 1")
        self.check_recovery(HEAD + " PadX FoilA Extra", "Extra", " Keep { COPY 1 }")
        for suffix in ('"unfinished', 'PadX "unfinished', 'pkg::"unfinished'):
            self.check(HEAD + " " + suffix, "validation.parse_error", '"unfinished')

    def test_named_layer_resolution(self):
        self.check(HEAD + " InputPad FoilA\n" + LAYERS)
        self.check(LAYERS + HEAD + ' "External" FoilA')
        self.check(LAYERS + "AliasA = COPY FoilA\n" + HEAD + ' "Pad [3]" AliasA')
        self.check("LAYER lib::FoilA 45\n" + HEAD + " lib::PadX Lib::foilA")
        self.check(LAYERS + HEAD + ' PadX "foilA"')
        self.check(HEAD + " PadX MissingA", "semantic.reference.undefined", "MissingA")
        self.check(HEAD + ' PadX "Missing A"', "semantic.reference.undefined", '"Missing A"',
                   strict=False, severity="warning")
        for suffix in ('"" FoilA', 'PadX ""'):
            self.check(LAYERS + HEAD + " " + suffix, "semantic.directive.invalid_value", '""')

    def test_separate_mapping_namespaces(self):
        first = LAYERS + HEAD + " PadX FoilA\n"
        self.check(first + HEAD + " padx FoilB")
        self.check(first + HEAD + ' "PadX" FoilB', PIN_DUP, '"PadX"', strict=False)
        self.check(first + HEAD + ' PadY "foila"', LAYER_DUP, '"foila"', strict=False)
        self.check(first + "PEX DEF MAP PadX FoilA")
        self.check(LAYERS + HEAD + " FOILB FoilA\n" + HEAD + " FOILA FoilB")
        src = first + HEAD + " PadX FoilA"
        self.check_diagnostics(src, [(code, "error", src.rindex(name), src.rindex(name)+len(name))
                                     for code, name in ((PIN_DUP, "PadX"), (LAYER_DUP, "FoilA"))])

    def test_conditional_ownership(self):
        row = HEAD + " pkg::PadX FoilA\n"
        guarded = LAYERS + "#IFDEF ChooseA\n" + row
        self.check(guarded + "#ELSE\n" + row + "#ENDIF")
        self.check(guarded + "#ENDIF\n#IFNDEF ChooseA\n" + row + "#ENDIF")
        self.check(guarded + "#ENDIF\n" + HEAD + " pkg::PadX FoilB", PIN_DUP, "pkg::PadX")
        self.check(guarded + HEAD + " Pkg::PadX foila\n#ENDIF", LAYER_DUP, "foila")
