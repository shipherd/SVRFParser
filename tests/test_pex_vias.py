"""Layer names, statement boundaries and deck-wide PEX mapping contracts."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


REQUIRED = "PEX MAP REQUIRED"
REPLACE = "PEX REPLACE VIANAME"
DEF_MAP = "PEX DEF MAP"
LAYERS = ("LAYER RouteLo 21\nLAYER RouteHi 22\nLAYER HoleA 23\n"
          "LAYER PatchA 24\nLAYER PatchB 25\n")
CONNECT = "CONNECT RouteLo RouteHi BY HoleA\n"


class PexViasTests(CrossParserChecks):
    def test_located_operands(self):
        for head, fields in (
            (REQUIRED, [('routeA', ast.LayerRef("ROUTEA"))]),
            (REQUIRED, [('"Two Words"', ast.StringLiteral("Two Words"))]),
            (REPLACE, [('lib::Hole', ast.LayerRef("LIB::HOLE")),
                       ('layer::"Fresh One"', ast.LayerRef("LAYER::Fresh One"))]),
            (REPLACE, [('"Hole A"', ast.StringLiteral("Hole A")), ('patch:7', ast.LayerRef("PATCH:7"))]),
            (DEF_MAP, [('pkg::PadName', ast.TraceName("pkg::PadName")), ('PEX::pin', ast.LayerRef("PEX::PIN"))]),
            (DEF_MAP, [('"Def Name"', ast.StringLiteral("Def Name")), ('"A B"', ast.StringLiteral("A B"))]),
        ):
            with self.subTest(head=head, fields=fields):
                body = head.lower().replace(" ", "\n ") + "\n " + " // wrapped\n ".join(s for s, _ in fields)
                src = "  " + body + "\nLAYER NextA 29"
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                for arg, (raw, want) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(want))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))
                self.assertEqual(following.name, "NEXTA")

    def test_adjacent_statements(self):
        for body in (REQUIRED + " RouteLo", REPLACE + " HoleA PatchA", DEF_MAP + " PinA RouteLo"):
            for tail in (" NextA = COPY RouteLo", " NextA { COPY RouteLo }", "\nRouteLo AND RouteHi",
                         "\nCOPY RouteHi", " PEX DEF MAP PinB RouteHi", "\nLAYER NextA 42"):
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

    def test_missing_name_preserves_following_statement(self):
        for prefix in (REQUIRED, REPLACE, DEF_MAP, REPLACE + " HoleA", DEF_MAP + " PinA"):
            self.check(prefix, "validation.parse_error")
            for site, tail in (("NextA", " NextA = COPY X"), ("NextA", "\nNextA { COPY X }"),
                               ("LAYER", "\nLAYER NextA 19"), ("RouteLo", "\nRouteLo AND RouteHi"),
                               ("PEX", "\nPEX DEF MAP PinB RouteHi")):
                with self.subTest(prefix=prefix, tail=tail):
                    self.check_recovery(prefix, site, tail)

    def test_invalid_or_extra_fields(self):
        for prefix in (REQUIRED, REPLACE + " HoleA", DEF_MAP + " PinA"):
            for suffix, site in ((" 12", "12"), (" (RouteLo)", "("), (" ns::", "::"),
                                 (" RouteLo Another", "Another"), (" RouteLo\n  49", "49"),
                                 (" RouteLo + RouteHi", "+"), (" RouteLo, RouteHi", ","),
                                 (" RouteLo [ Fake = 1\n Other = 2 ]", "[")):
                with self.subTest(prefix=prefix, suffix=suffix):
                    self.check_recovery(prefix + suffix, site, "\nNextA = COPY X")
        self.check_recovery(REPLACE + " HoleA PatchA PatchB", "PatchB", " NextA { COPY X }")
        self.check_recovery(REQUIRED + " RouteLo REQUIRED RouteHi", "REQUIRED", "\nLAYER NextA 17")

    def test_nonempty_names_and_layer_resolution(self):
        for text in (REQUIRED + ' ""', REPLACE + ' "" RouteLo', REPLACE + ' HoleA ""',
                     DEF_MAP + ' "" RouteLo', DEF_MAP + ' PinA ""'):
            with self.subTest(text=text):
                self.check(LAYERS + CONNECT + text, "semantic.directive.invalid_value", '""')
        self.check(DEF_MAP + " ExternalName Later\nLAYER Later 12")
        self.check(LAYERS + 'AliasA = COPY RouteLo\n' + DEF_MAP + ' "Raw Name" AliasA')
        self.check(DEF_MAP + ' FreeName "No Layer"', "semantic.reference.undefined", '"No Layer"')
        self.check("PEX MAP ModelA UnknownA\n" + REQUIRED + " UnknownA", "semantic.reference.undefined", "UnknownA",
                   strict=False, severity="warning")

    def test_def_map_is_one_to_one(self):
        first = DEF_MAP + " PadA RouteLo\n"
        self.check(LAYERS + first + DEF_MAP + ' "PadA" RouteHi', "semantic.pex.duplicate_def_layer", '"PadA"')
        self.check(LAYERS + first + DEF_MAP + ' PadB "routeLo"', "semantic.pex.duplicate_svrf_layer", '"routeLo"')
        self.check(LAYERS + "#IFDEF SideA\n" + first + "#ELSE\n" + first + "#ENDIF")
        self.check(LAYERS + first + DEF_MAP + " RouteLo RouteHi")

    def test_required_mapping_uses_physical_operands(self):
        src = (LAYERS + REQUIRED + " RouteHi\n" + REQUIRED + ' "RouteLo"\n' + REQUIRED + " RouteHi\n"
               'PEX MAP SHORT ModelA RouteLo "RouteHi"')
        self.trees(src)
        self.check(src)
        self.check("LAYER ns::SignalA 31\nPEX MAP Lib::ModelA ns::SignalA\n" + REQUIRED + " ns::SignalA")
        for calibrated in ('"SHORT"', 'short::ModelA'):
            self.check(LAYERS + "PEX MAP " + calibrated + " RouteLo\n" + REQUIRED + " RouteLo")
        self.check(LAYERS + "PEX MAP RouteLo RouteHi\n" + REQUIRED + " RouteLo",
                   "semantic.pex.required_mapping", "RouteLo")
        self.check(LAYERS + REQUIRED + " RouteLo", "semantic.pex.required_mapping", "RouteLo")
        partial = LAYERS + "#IFDEF ModeA\nPEX MAP ModelA RouteLo\n#ENDIF\n" + REQUIRED + " RouteLo"
        self.check(partial, "semantic.pex.required_mapping", "RouteLo", strict=False, severity="warning")
        self.check(partial, "semantic.pex.required_mapping", "RouteLo")

    def test_required_mapping_exception_severity(self):
        prefix = LAYERS + REQUIRED + " RouteLo\n"
        setting = "PEX EXCEPTION SEVERITY LVS_REQUIRED_MODEL_LAYER "
        self.check(prefix + setting + "0")
        self.check(prefix + setting + "1", "semantic.pex.required_mapping", "RouteLo",
                   strict=False, severity="warning")
        self.check(prefix + setting + "2", "semantic.pex.required_mapping", "RouteLo", strict=False)
        self.check(prefix + "#IFDEF ModeA\nPEX MAP ModelA RouteLo\n#ELSE\n" + setting + "0\n#ENDIF")

    def test_invalid_severity_cannot_change_mapping_diagnostic(self):
        prefix = LAYERS + REQUIRED + " RouteLo\nPEX EXCEPTION SEVERITY LVS_REQUIRED_MODEL_LAYER "
        site = prefix.rindex("RouteLo")
        self.check(prefix + "10e-1", "semantic.pex.required_mapping", "RouteLo", strict=False, severity="warning")
        for value in ("1.00000000000000001", "(1.00000000000000001)", "1e-400"):
            self.check_diagnostics(prefix + value, [
                ("semantic.directive.invalid_value", "error", len(prefix), len(prefix) + len(value)),
                ("semantic.pex.required_mapping", "error", site, site + len("RouteLo")),
            ], strict=False)

    def test_replacement_connectivity(self):
        src = (LAYERS + REPLACE + " HoleA PatchA\n" + REPLACE + ' "holeA" PatchB\n'
               + CONNECT + "LVS DB CONNECTIVITY LAYER PatchA PatchB")
        self.trees(src)
        self.check(src)
        self.check(LAYERS + CONNECT + "CONNECT PatchA\n" + REPLACE + " HoleA PatchA")
        self.check(LAYERS + CONNECT + REPLACE + " RouteLo RouteHi", "semantic.pex.via_layer", "RouteLo")
        self.check(LAYERS + CONNECT + "LVS DB LAYER PatchA\n" + REPLACE + " HoleA PatchA",
                   "semantic.pex.physical_layer", "PatchA")
        self.check(LAYERS + "#IFDEF ModeA\n" + CONNECT + "#ENDIF\nCONNECT PatchB\n" + REPLACE + " HoleA PatchB",
                   "semantic.pex.via_layer", "HoleA", strict=False, severity="warning")
