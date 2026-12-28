"""Typed layer replacement, guarded connectivity and error recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_vias
from tests.parser_checks import CrossParserChecks


HEAD = "PEX REPLACE"
LAYERS = "LAYER WireA 11\nLAYER WireB 12\nLAYER HoleA 13\nLAYER PatchA 14\n"
CONNECT = "CONNECT WireA WireB BY HoleA\n"
DB = "LVS DB CONNECTIVITY LAYER PatchA\n"


class PexReplaceTests(CrossParserChecks):
    def test_located_fields(self):
        for fields in (
            [('inSide', ast.GeometryOption("INSIDE", [])), ('lib::"Wire A"', ast.LayerRef("LIB::Wire A")),
             ('"Patch A"', ast.StringLiteral("Patch A"))],
            [('inside::Wire', ast.LayerRef("INSIDE::WIRE")), ('vianame:7', ast.LayerRef("VIANAME:7"))],
            [('vianame::Wire', ast.LayerRef("VIANAME::WIRE")), ('"INSIDE"', ast.StringLiteral("INSIDE"))],
            [('"VIANAME"', ast.StringLiteral("VIANAME")), ('InsideX', ast.LayerRef("INSIDEX"))],
        ):
            with self.subTest(fields=fields):
                body = "pex\n replace\n " + " // wrapped\n ".join(raw for raw, _ in fields)
                src = "  " + body
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertEqual(node.keywords, HEAD.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, len(src)))
                for (role, arg), (raw, expected) in zip(pex_vias.fields(node), fields, strict=True):
                    self.assertEqual(role, "literal" if isinstance(expected, ast.GeometryOption) else "layer")
                    self.assertTrue(arg.structurally_equal(expected))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw)+len(raw)))

    def test_boundaries(self):
        body = HEAD + " INSIDE WireA PatchA"
        for tail in (" Inside = COPY WireA", " Vianame { COPY WireB }", " AND WireA WireB",
                     "\nWireA INSIDE PatchA", " (WireA AND WireB) INTERACT PatchA",
                     " INSIDE EDGE WireA WireB", "\nPEX REPLACE VIANAME HoleA PatchA"):
            with self.subTest(tail=tail):
                tree, _ = self.trees(body + tail)
                node, following = tree.statements
                self.assertEqual((node.source_text, following.source_text), (body, tail.strip()))

    def test_bad_fields_keep_following_statement(self):
        for suffix in ("", " INSIDE", " WireA", " INSIDE WireA"):
            self.check(HEAD + suffix, "validation.parse_error")
        for suffix, site, tail in (
            ("", "VIANAME", "VIANAME = COPY WireA"), ("", "INSIDE", "INSIDE { COPY WireA }"),
            (" INSIDE WireA", "WireB", "WireB AND PatchA"), (" WireA", "PEX", "PEX REPLACE HoleA PatchA"),
            (" INSIDE INSIDE WireA PatchA", "INSIDE", "LAYER KeepA 31"),
            (" INSIDE VIANAME HoleA PatchA", "VIANAME", "LAYER KeepA 31"),
            (" WireA PatchA INSIDE", "INSIDE", "LAYER KeepA 31"),
            (" WireA 45", "45", "LAYER KeepA 31"), (" INSIDE WireA ns::", "::", "KeepA = COPY WireB"),
            (" WireA PatchA Extra", "Extra", "KeepA = COPY WireA"),
            (" INSIDE WireA PatchA [ X = 1\n Y = 2 ]", "[", "KeepA = COPY WireB"),
        ):
            with self.subTest(suffix=suffix, tail=tail):
                src = HEAD + suffix + "\n" + tail
                self.check(src, "validation.parse_error", site)
                tree, ds = parse_with_diagnostics(src)
                self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                error, kept = tree.statements
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (HEAD + suffix, tail))
                if os.getenv("SVRF_NATIVE_EXE"):
                    self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_connectivity_roles(self):
        src = (LAYERS + 'PEX REPLACE INSIDE "wirea" PatchA\nPEX REPLACE WireA WireB\n'
               'PEX REPLACE HoleA PatchA\nPEX REPLACE VIANAME HoleA PatchA\n' + CONNECT + DB)
        self.trees(src)
        self.check(src)
        for body, code, site in (("INSIDE HoleA PatchA", "conductor_layer", "HoleA"),
                                 ("PatchA WireA", "lvs_layer", "PatchA"),
                                 ("VIANAME WireA PatchA", "via_layer", "WireA")):
            self.check(LAYERS + CONNECT + DB + HEAD + " " + body, "semantic.pex." + code, site)
        self.check(LAYERS + CONNECT + "LVS DB LAYER PatchA\nPEX REPLACE WireA PatchA",
                   "semantic.pex.physical_layer", "PatchA", strict=False)
        for body in ('INSIDE "" WireA', 'WireA ""'):
            self.check(LAYERS + CONNECT + HEAD + " " + body, "semantic.directive.invalid_value", '""')

    def test_conditional_roles(self):
        prefix = LAYERS + DB + "#IFDEF ModeA\n" + CONNECT + "#ELSE\nCONNECT HoleA\n#ENDIF\n"
        self.check(prefix + HEAD + " HoleA PatchA")
        src = prefix + HEAD + " INSIDE HoleA PatchA"
        self.check(src, "semantic.pex.conductor_layer", "HoleA", strict=False, severity="warning")
        self.check(src, "semantic.pex.conductor_layer", "HoleA")
