"""Capacitance effects, layer and device selectors, and guarded recovery."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, typed_directives
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks


BASE = "PEX IGNORE CAPACITANCE"
VIANAME = BASE + " VIANAME"
LAYERS = "LAYER RoadA 41\nLAYER RoadB 42\nLAYER MaskX 43\n"
MAPS = "PEX MAP RouteA RoadA\nPEX MAP RouteB RoadB\n"


class PexIgnCapacitanceTests(CrossParserChecks):
    def test_effects(self):
        for flags, selectors in (
            ("ALL", "RoadA"),
            ("ALL SUBSTRATE", "VIA RoadA RoadB"),
            ("GLOBAL ALL", "RoadA VIA RoadA RoadB RoadB"),
            ("GLOBAL ALL SUBSTRATE", "VIA RoadA RoadB VIA RoadB RoadA"),
            ("FRINGE", "RoadA RoadB MaskX"),
            ("PLATE GLOBAL", "RoadA RoadB"),
            ("NEARBODY", "RoadA RoadB"),
            ("NEARBODY GLOBAL", "VIA RoadA RoadB"),
            ("NEARBODY", "RoadA VIA RoadA RoadB"),
            ("INTRINSIC FRINGE GLOBAL", "RoadA"),
            ("INTRINSIC PLATE", "RoadA RoadB"),
            ("INTRINSIC ALL", "VIA RoadA RoadB"),
            ("GLOBAL INTRINSIC ALL", "RoadA RoadB"),
            ("COUPLING", "RoadA"),
            ("COUPLING INTRINSIC", "RoadA VIA RoadA RoadB"),
            ("COUPLING GLOBAL INTRINSIC", "VIA RoadA RoadB RoadA"),
            ("DEVICE", "RoadA MaskX"),
            ("DEVICE GLOBAL INTRINSIC ENDCAP CFINTRINSIC", "RoadA RoadB MaskX"),
            ("DEVICE ENDCAP", "RoadA MaskX"),
            ("DEVICE CFINTRINSIC", "RoadB MaskX"),
            ("DEVICE INTRINSIC", 'RoadA RoadB CELL SubBlock "Small Cell"'),
            ("DEVICE GLOBAL", 'RoadB CELL_LIST GroupA "GroupB"'),
        ):
            with self.subTest(flags=flags, selectors=selectors):
                src = (LAYERS + MAPS + "LAYOUT CELL LIST GroupA PadA\nLAYOUT CELL LIST GroupB PadB\n"
                       + BASE + " " + flags.lower().replace(" ", "\n ") + "\n " + selectors)
                tree, _ = self.trees(src)
                node = tree.statements[-1]
                self.assertEqual(node.keywords, BASE.split())
                self.assertEqual(node.end_offset, len(src))
                for key, arg in zip(flags.split(), node.arguments[:len(flags.split())], strict=True):
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments, arg.source_text), (key, [], key.lower()))
                self.check(src)

    def test_located_operands(self):
        for command, fields, roles in (
            (BASE, [('all', ast.GeometryOption("ALL", [])),
                    ('via::Road', ast.LayerRef("VIA::ROAD")),
                    ('vIa lib:7\n layer::"Mid Zone"', ast.GeometryOption("VIA", [
                        ast.LayerRef("LIB:7"), ast.LayerRef("LAYER::Mid Zone")])),
                    ('"GLOBAL"', ast.StringLiteral("GLOBAL"))], ["layer"] * 4),
            (BASE, [('device', ast.GeometryOption("DEVICE", [])),
                    ('cell::Line', ast.LayerRef("CELL::LINE")),
                    ('cell Top/Blk-A "Shift Area"', ast.GeometryOption("CELL", [
                        ast.TraceName("Top/Blk-A"), ast.StringLiteral("Shift Area")]))],
             ["layer", "literal", "literal"]),
            (BASE, [('device', ast.GeometryOption("DEVICE", [])),
                    ('"Gate A"', ast.StringLiteral("Gate A")),
                    ('cell_list RootSet "PadSet"', ast.GeometryOption("CELL_LIST", [
                        ast.LayerRef("RootSet"), ast.StringLiteral("PadSet")]))], ["layer", "literal", "literal"]),
            (VIANAME, [('viaName::Cut', ast.LayerRef("VIANAME::CUT")),
                       ('"VIA"', ast.StringLiteral("VIA")), ('Layer:9', ast.LayerRef("LAYER:9"))], ["layer"] * 3),
        ):
            with self.subTest(command=command, fields=fields):
                body = command.lower().replace(" ", "\n ") + "\n " + " // wrap\n ".join(s for s, _ in fields)
                src = "  " + body + "\nLAYER KeepA 71"
                tree, _ = self.trees(src)
                node, kept = tree.statements
                self.assertEqual((node.start_offset, node.end_offset), (2, len(body)+2))
                self.assertEqual((node.keywords, kept.name), (command.split(), "KEEPA"))
                family = typed_directives.family_for(tuple(node.keywords), node.arguments)
                items = typed_directives.argument_roles(family, tuple(node.keywords), node)
                self.assertEqual([role for role, _ in items], roles)
                cursor = 2 + len(command.lower().replace(" ", "\n "))
                for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(expected))
                    first = src.index(raw, cursor)
                    cursor = first + len(raw)
                    self.assertEqual((arg.start_offset, arg.end_offset), (first, cursor))
                    if isinstance(arg, ast.GeometryOption) and arg.arguments:
                        left, right = arg.arguments
                        self.assertEqual(left.start_offset, first + len(arg.kind) + 1)
                        self.assertEqual(right.end_offset, cursor)
                        self.assertEqual(src[left.end_offset:right.start_offset].strip(), "")

    def test_boundaries(self):
        for body in ("ALL VIA RoadA RoadB", "DEVICE RoadA MaskX", "DEVICE RoadA CELL SubA",
                     "DEVICE RoadB CELL_LIST GroupA", "VIANAME CutA CutB"):
            for following in (" VIA = COPY RoadA", " CELL { COPY RoadB }", "\nNextA::Sub = COPY RoadA",
                              "\nRoadA AND RoadB", " (RoadA AND RoadB) INTERACT MaskX", "\nCOPY RoadA",
                              "\nDEVICE LAYER RoadA", " LAYER KeepA 73", "\n" + BASE + " ALL RoadB"):
                with self.subTest(body=body, following=following):
                    first = BASE + " " + body
                    tree, _ = self.trees(first + following)
                    node, kept = tree.statements
                    self.assertEqual((node.source_text, kept.source_text), (first, following.strip()))

    def test_false_prefixes_and_empty_heads(self):
        for command in (BASE, VIANAME):
            self.check(command, "semantic.directive.missing_argument", command)
            for following in ("VIANAME = COPY RoadA", "VIANAME::Sub = COPY RoadA", "VIANAME { COPY RoadB }"):
                tree, _ = self.trees(command + " " + following)
                node, kept = tree.statements
                self.assertEqual((node.keywords, node.arguments), (command.split(), []))
                self.assertEqual((node.source_text, kept.source_text), (command, following))
        for suffix in ("VIANAMEX", '"VIANAME"', "VIANAME::Cut"):
            command, _ = match_tokens(list(Lexer(BASE + " " + suffix).tokens()), 0)
            self.assertEqual(command.name, BASE)

    def test_prefix_operations_after_required_names(self):
        for body in ("ALL RoadA", "COUPLING VIA RoadA RoadB", "FRInge RoadA RoadB", "VIANAME CutA",
                     "DEVICE RoadA MaskX", "DEVICE RoadA CELL TopA", "DEVICE RoadA CELL_LIST GroupA"):
            first = BASE + " " + body
            tree, _ = self.trees(first + " AND LeftA RightB")
            node, kept = tree.statements
            self.assertEqual((node.source_text, kept.source_text), (first, "AND LeftA RightB"))
        tree, _ = self.trees(BASE + "\nDEVICE LAYER RoadA")
        node, kept = tree.statements
        self.assertEqual((node.source_text, kept.source_text), (BASE, "DEVICE LAYER RoadA"))

    def check_recovery(self, body, site, following):
        src = BASE + " " + body + following
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((kept.start_offset, kept.source_text), (len(src)-len(following.strip()), following.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_incomplete_fields(self):
        for body in ("ALL", "GLOBAL", "INTRINSIC", "FRINGE RoadA", "PLATE GLOBAL RoadA",
                     "COUPLING INTRINSIC VIA", "NEARBODY VIA RoadA", "DEVICE RoadA",
                     "DEVICE INTRINSIC RoadA CELL", "DEVICE RoadA CELL_LIST"):
            self.check(BASE + " " + body, "validation.parse_error")
            for site, following in (("KeepA", " KeepA = COPY RoadA"), ("KeepA", "\nKeepA { COPY RoadA }"),
                                    ("LAYER", "\nLAYER KeepA 17"), ("LeftA", "\nLeftA AND RightA")):
                with self.subTest(body=body, following=following):
                    self.check_recovery(body, site, following)

    def test_malformed_fields(self):
        for body, site in (
            ("UnknownA RoadA", "UnknownA"), ("GLOBAL FRINGE RoadA RoadB", "FRINGE"),
            ("ALL GLOBAL RoadA", "GLOBAL"), ("INTRINSIC NEARBODY RoadA", "NEARBODY"),
            ("GLOBAL INTRINSIC ALL SUBSTRATE RoadA", "SUBSTRATE"),
            ("PLATE RoadA VIA RoadA RoadB", "VIA"), ("INTRINSIC FRINGE VIA RoadA RoadB", "VIA"),
            ("NEARBODY VIA RoadA VIA RoadB MaskX", "VIA"), ("COUPLING SUBSTRATE RoadA", "SUBSTRATE"),
            ("ALL RoadA,\nRoadB", ","), ("ALL RoadA [ FakeA = 1\nFakeB = 2 ]", "["),
            ("ALL VIA RoadA 17", "17"), ("DEVICE CELL TopA", "CELL"),
            ("DEVICE ENDCAP RoadA CELL PadA", "CELL"), ("DEVICE CFINTRINSIC ENDCAP RoadB MaskX", "ENDCAP"),
            ("DEVICE RoadA CELL PadA CELL_LIST GroupA", "CELL_LIST"),
            ("DEVICE RoadA CELL_LIST GroupA CELL PadA", "CELL"),
            ("VIANAME CutA 19", "19"), ("VIANAME lib::", "::"), ("ALL VIA RoadA lib:", ":"),
        ):
            with self.subTest(body=body):
                self.check_recovery(body, site, "\nKeepA = COPY RoadA")

    def test_semantic_roles(self):
        for body in ("ALL RoadA MissingA", "COUPLING VIA MissingA RoadB", "DEVICE MissingA MaskX",
                     "DEVICE RoadA MissingA", "VIANAME RoadA MissingA"):
            self.check(LAYERS + BASE + " " + body, "semantic.reference.undefined", "MissingA")
        for body in ('ALL ""', 'ALL VIA "" RoadB', 'DEVICE RoadA ""', 'DEVICE RoadA CELL ""', 'VIANAME ""'):
            self.check(LAYERS + BASE + " " + body, "semantic.directive.invalid_value", '""')
        for body in ("ALL EdgeA", "ALL VIA RoadA EdgeA", "DEVICE RoadA EdgeA", "VIANAME EdgeA"):
            self.check(LAYERS + "EdgeA = ANGLE RoadA == 45\n" + BASE + " " + body,
                       "semantic.pex.polygon", "EdgeA")
        use = LAYERS + BASE + " DEVICE RoadA CELL_LIST "
        self.check(use + '"Bad*"', "semantic.cell_list.list_name", '"Bad*"')
        self.check(use + "AbsentA", "semantic.cell_list.unknown_cell_list", "AbsentA")
        self.check(use + "GroupA\nLAYOUT CELL LIST GroupA BlockA")
        self.check(LAYERS + "#IFDEF OptA\nLAYOUT CELL LIST GroupA BlockA\n#ENDIF\n"
                   + BASE + " DEVICE RoadA CELL_LIST GroupA", "semantic.cell_list.conditional_cell_list",
                   "GroupA", strict=False, severity="warning")

    def test_configuration(self):
        use = BASE + " GLOBAL ALL VIA RoadA RoadB"
        self.check(LAYERS + use + "\n" + MAPS)
        self.check(LAYERS + "PEX MAP RouteA RoadA\n" + use, "semantic.pex.required_mapping", "RoadB")
        self.check(LAYERS + "PEX MAP RouteA RoadA\n#IFDEF OptA\nPEX MAP RouteB RoadB\n#ENDIF\n" + use,
                   "semantic.pex.required_mapping", "RoadB", strict=False, severity="warning")
        self.check(LAYERS + "#IFDEF OptA\n" + MAPS + "#ELSE\n" + MAPS + "#ENDIF\n" + use)
        plain = BASE + " ALL RoadA"
        other = "PEX ELAYER ExtA RoadB 12"
        self.check(LAYERS + plain + "\n" + other, "semantic.pex.elayer_conflict", plain, strict=False)
        self.check(LAYERS + "#IFDEF OptA\n" + plain + "\n#ELSE\n" + other + "\n#ENDIF")
