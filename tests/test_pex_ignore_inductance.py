"""Located layers, statement boundaries and guarded inductance exclusions."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_ignore_inductance
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


HEAD = "PEX IGNORE INDUCTANCE"
LAYERS = "LAYER TrackA 21\nLAYER TrackB 22\nLAYER TagA 23\n"


class PexIgnoreInductanceTests(CrossParserChecks):
    def test_located_layers_and_roles(self):
        for fields in (
            [('gLoBaL', ast.GeometryOption("GLOBAL", [])),
             ('trackA', ast.LayerRef("TRACKA")),
             ('lib::Top:3', ast.LayerRef("LIB::TOP:3")),
             ('"BlockA/Route-B"', ast.StringLiteral("BlockA/Route-B"))],
            [('global::Mx', ast.LayerRef("GLOBAL::MX")),
             ('"Global"', ast.StringLiteral("Global")),
             ('pex::"Via Cap"', ast.LayerRef("PEX::Via Cap")),
             ('layer:7', ast.LayerRef("LAYER:7"))],
        ):
            with self.subTest(fields=fields):
                body = "pEx\n Ignore inductance\n " + " // wrap\n ".join(raw for raw, _ in fields)
                src = "  " + body + "\nLAYER KeepA 91"
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertEqual((node.keywords, kept.name), (HEAD.split(), "KEEPA"))
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                roles = annotate_expression_contexts(tree)
                expected_roles = []
                formatted = SvrfPrinter().emit(tree)
                for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(expected))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))
                    self.assertEqual(arg.source_text, raw)
                    if not isinstance(expected, ast.GeometryOption):
                        self.assertEqual(roles.semantic_context_for(arg), "layer")
                        self.assertIn(raw, formatted)
                        expected_roles.append(("layer", arg))
                self.assertEqual(list(pex_ignore_inductance.fields(node)), expected_roles)

    def test_false_prefixes(self):
        for suffix in ('INDUCTANCEX A', '"INDUCTANCE" A', 'INDUCTANCE::Key', 'INDUCTANCE:8',
                       'INDUCTANCE = COPY A', 'INDUCTANCE { COPY A }'):
            with self.subTest(suffix=suffix):
                src = "PEX IGNORE " + suffix
                match = match_tokens(list(Lexer(src).tokens()), 0)
                self.assertTrue(match is None or match[0].name != HEAD)
                tree, _ = self.trees(src)
                self.assertEqual(tree.statements[0].keywords, ["PEX", "IGNORE"])
                if "=" in suffix or "{" in suffix:
                    self.assertEqual(tree.statements[1].source_text, suffix)

    def test_boundaries(self):
        for layers in ("TrackA", "GLOBAL TrackA", 'GlobalX "TrAcK" lib::Via'):
            first = HEAD + " " + layers
            for tail in (" GLOBAL = COPY A", " GLOBAL { COPY A }", " Keep::A = COPY B",
                         " LAYER KeepA 13", " LeftA AND RightA", "\n(LeftA AND RightA) INTERACT ViaA",
                         "\nCOPY A", "\n" + HEAD + " TrackB", " PEX IGNORE RESISTANCE TrackA"):
                with self.subTest(first=first, tail=tail):
                    tree, _ = self.trees(first + tail)
                    node, kept = tree.statements
                    self.assertEqual((node.source_text, kept.source_text), (first, tail.strip()))
        for layer in ("TrackA", "GLOBAL TrackA", 'lib::"Line B"'):
            first = HEAD + " " + layer
            tree, _ = self.trees(first + " AND LeftA RightA")
            node, kept = tree.statements
            self.assertEqual((node.source_text, kept.source_text), (first, "AND LeftA RightA"))

    def recovery(self, body, site, tail):
        src = body + tail
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.start_offset, error.end_offset), (0, len(body)))
        self.assertEqual((kept.start_offset, kept.end_offset), (len(src) - len(tail.strip()), len(src)))
        self.assertEqual(kept.source_text, tail.strip())
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_required_layer(self):
        for body in (HEAD, HEAD + " GLOBAL"):
            self.check(body, "validation.parse_error")
            for site, tail in (("KeepA", " KeepA = COPY X"), ("GLOBAL", "\nGLOBAL { COPY X }"),
                               ("LAYER", "\nLAYER KeepA 17"), ("LeftA", " LeftA AND RightA"),
                               ("COPY", "\nCOPY AND LeftA RightA"), ("LeftA", " LeftA AND COPY RightA"),
                               ("LeftA", "\nLeftA NOT INTERACT RightA"),
                               ("COPY", "\nCOPY X"), ("PEX", "\nPEX MAP ModelA TrackA")):
                with self.subTest(body=body, tail=tail):
                    self.recovery(body, site, tail)

    def test_malformed_layers(self):
        for suffix, site in (("GLOBAL GLOBAL TrackA", "GLOBAL"), ("TrackA GLOBAL TrackB", "GLOBAL"),
                             ("GLOBAL 19", "19"), ("TrackA, TrackB", ","), ("TrackA + TrackB", "+"),
                             ("TrackA [ FakeA = 1\n FakeB = 2 ]", "["), ("TrackA Lib::", "::"),
                             ("GLOBAL Lib:", ":"), ('"Bad', '"Bad'), ("Track?", "Track?")):
            with self.subTest(suffix=suffix):
                self.recovery(HEAD + " " + suffix, site, "\nKeepA = COPY X")
        self.recovery(HEAD + " Lib::", "::", " KeepA = COPY X")

    def test_named_layer_references(self):
        self.check(LAYERS + 'DerivedA = TrackA AND TrackB\n' + HEAD + ' TrackA "TrackB" DerivedA')
        for layer in ("Missing", '"MiSsInG"', "Lib::Missing"):
            self.check(LAYERS + HEAD + " TrackA " + layer, "semantic.reference.undefined", layer)
        for suffix in ('""', 'GLOBAL ""', 'TrackA ""'):
            self.check(LAYERS + HEAD + " " + suffix, "semantic.directive.invalid_value", '""')

    def test_global_requires_each_physical_mapping(self):
        mapping = 'PEX MAP SHORT ModelA "trackA" (5) TrackB (TagA)\n'
        use = HEAD + " GLOBAL TrackA TrackB"
        self.check(LAYERS + use + "\n" + mapping)
        self.check(LAYERS + mapping + use + " TagA", "semantic.pex.required_mapping", "TagA")
        self.check(LAYERS + "PEX MAP TrackA TrackB\n" + use, "semantic.pex.required_mapping", "TrackA", strict=False)
        guarded = "PEX MAP ModelB TrackA\n#IFDEF EnableA\nPEX MAP ModelC TrackB\n"
        partial = LAYERS + guarded + "#ENDIF\n" + use
        self.check(partial, "semantic.pex.required_mapping", "TrackB", strict=False, severity="warning")
        self.check(partial, "semantic.pex.required_mapping", "TrackB")
        self.check(LAYERS + guarded + "#ELSE\nPEX MAP ModelD TrackB\n#ENDIF\n" + use)

    def test_conflict_coverage(self):
        use = HEAD + " TrackA"
        for other, code in (("pex elayer CalA TrackB 12", "semantic.pex.elayer_conflict"),
                            ("LAYOUT SYSTEM LEFDEF", "semantic.pex.lefdef_conflict"),
                            ("LAYOUT SYSTEM2 LEFDEF\nLAYOUT PATH2 test.def test.lef\nLAYOUT PRIMARY2 TopA",
                             "semantic.pex.lefdef_conflict")):
            with self.subTest(other=other):
                self.check(LAYERS + use + "\n" + other, code, use, strict=False)
                self.check(LAYERS + other + "\n" + use, code, use)
                self.check(LAYERS + "#IFDEF Foo\n" + use + "\n#ELSE\n" + other + "\n#ENDIF")
                self.check(LAYERS + "#IFDEF Foo\n" + other + "\n#ENDIF\n" + use, code, use,
                           strict=False, severity="warning")
        for other in ('PEX "ELAYER" A B 9', "PEX ELAYER::Alt A B 9", "LAYOUT SYSTEM GDSII"):
            self.check(LAYERS + use + "\n" + other)
