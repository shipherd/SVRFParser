"""Resistance exclusions, name filters and device scope."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_ign_resistance
from svrf_parser.expression_contexts import annotate_expression_contexts
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


IGNORE = "PEX IGNORE RESISTANCE"
DEVICE = IGNORE + " DEVICE"
LAYERS = "LAYER LineA 51\nLAYER LineB 52\nLAYER TagA 53\n"


class PexIgnoreResistanceTests(CrossParserChecks):
    def test_layer_and_device_fields(self):
        cases = (
            (IGNORE, [('global', ast.GeometryOption("GLOBAL", [])),
                      ('Indie', ast.GeometryOption("INDIE", [])),
                      ('via::RoadA', ast.LayerRef("VIA::ROADA")),
                      ('"Global"', ast.StringLiteral("Global")),
                      ('pex::"High Zone"', ast.LayerRef("PEX::High Zone"))]),
            (DEVICE, [('cell::RoadA', ast.LayerRef("CELL::ROADA")),
                      ('"VIA"', ast.StringLiteral("VIA")),
                      ('marker::Flag', ast.LayerRef("MARKER::FLAG"))]),
            (DEVICE, [('global', ast.GeometryOption("GLOBAL", [])),
                      ('except', ast.GeometryOption("EXCEPT", [])),
                      ('LineA', ast.LayerRef("LINEA")),
                      ('VIA lib:3 "Side B"', ast.GeometryOption("VIA", [
                          ast.LayerRef("LIB:3"), ast.StringLiteral("Side B")])),
                      ('via LineB LineC', ast.GeometryOption("VIA", [ast.LayerRef("LINEB"), ast.LayerRef("LINEC")])),
                      ('cell "uRoot/Unit*" Sub::CellA', ast.GeometryOption("CELL", [
                          ast.StringLiteral("uRoot/Unit*"), ast.TraceName("Sub::CellA")]))]),
            (DEVICE, [('lineA', ast.LayerRef("LINEA")),
                      ('cell_list GroupX "GroupY"', ast.GeometryOption("CELL_LIST", [
                          ast.LayerRef("GroupX"), ast.StringLiteral("GroupY")]))]),
        )
        for title, fields in cases:
            with self.subTest(title=title, fields=fields):
                body = title.lower().replace(" ", "\n ") + "\n " + " // wrap\n ".join(s for s, _ in fields)
                src = "  " + body + "\nLAYER NextA 41"
                tree, _ = self.trees(src)
                node, following = tree.statements
                self.assertEqual(node.keywords, title.split())
                self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                self.assertEqual(following.name, "NEXTA")
                for arg, (raw, expected) in zip(node.arguments, fields, strict=True):
                    self.assertTrue(arg.structurally_equal(expected))
                    self.assertEqual((arg.start_offset, arg.end_offset), (src.index(raw), src.index(raw) + len(raw)))

    def test_via_pairs_and_name_filters(self):
        body = ('vianame via::Old\nVIA Lib::low "Far B"\n vianame\nPkg::Cut "Dual Hole"'
                '\nVIANAME MoreA MoreB\nvia LineB LineC')
        tree, _ = self.trees(IGNORE + " " + body)
        first, pair, other, last = tree.statements[0].arguments
        self.assertEqual([x.kind for x in (first, pair, other, last)], ["VIANAME", "VIA", "VIANAME", "VIA"])
        self.assertEqual(first.arguments[0].name, "via::Old")
        self.assertEqual(pair.source_text, 'VIA Lib::low "Far B"\n vianame\nPkg::Cut "Dual Hole"')
        low, high, names = pair.arguments
        self.assertEqual((low.name, high.value, names.kind), ("LIB::LOW", "Far B", "VIANAME"))
        self.assertEqual(names.source_text, 'vianame\nPkg::Cut "Dual Hole"')
        self.assertTrue(names.arguments[0].structurally_equal(ast.TraceName("Pkg::Cut")))
        self.assertEqual(names.arguments[1].source_text, '"Dual Hole"')
        self.assertEqual([n.name for n in other.arguments], ["MoreA", "MoreB"])
        self.assertEqual([n.name for n in last.arguments], ["LINEB", "LINEC"])
        self.assertIn("Lib::low", SvrfPrinter().emit(tree))

    def test_prefixes_and_statement_boundaries(self):
        for first in ("device::Area", "MARKER:8", "global::Mode", 'VIANAME "Cell"', "VIA LineA LineB",
                      "DEVICE PinA TagA", "DEVICE LineA CELL CellA"):
            body = IGNORE + " " + first
            for tail in (" VIA = COPY A", " CELL_LIST { COPY B }", " next::A = COPY B", " LAYER Adj 61",
                         " LineA AND LineB", "\n(LineA AND LineB) INTERACT TagA", "\nCOPY A",
                         "\n" + IGNORE + " MARKER LineB TagA", "\n" + DEVICE + " LineB CELL ChipA"):
                with self.subTest(body=body, tail=tail):
                    tree, _ = self.trees(body + tail)
                    node, following = tree.statements
                    self.assertEqual(node.keywords, (DEVICE if first.startswith("DEVICE ") else IGNORE).split())
                    self.assertEqual(node.source_text, body)
                    self.assertEqual(following.source_text, tail.strip())

    def recovery(self, body, site, tail):
        src = body + tail
        self.check(src, "validation.parse_error", site)
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.start_offset, error.end_offset), (0, len(body)))
        self.assertEqual(kept.source_text, tail.strip())
        self.assertEqual(kept.start_offset, len(src) - len(tail.strip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_fields_do_not_borrow_the_next_statement(self):
        for prefix in ("", " GLOBAL", " GLOBAL INDIE", " VIA", " VIA LowA", " VIA LowA TopA VIANAME",
                       " VIANAME", " DEVICE", " DEVICE PinA", " DEVICE GLOBAL LineA TagA",
                       " DEVICE EXCEPT LineA TagA", " DEVICE LineA VIA LowA TopA", " DEVICE LineA CELL",
                       " DEVICE LineA CELL_LIST"):
            body = IGNORE + prefix
            self.check(body, "validation.parse_error")
            for site, tail in (("NextA", " NextA = COPY X"), ("NextA", "\nNextA { COPY X }"),
                               ("LAYER", "\nLAYER NextA 41"), ("LeftA", "\nLeftA AND RightA")):
                with self.subTest(body=body, tail=tail):
                    self.recovery(body, site, tail)
        self.recovery(IGNORE, "DEVICE", " DEVICE = COPY X")
        self.recovery(IGNORE, "MARKER", " MARKER { COPY X }")

    def test_malformed_fields(self):
        for suffix, site in (
            ("GLOBAL GLOBAL A", "GLOBAL"), ("INDIE GLOBAL A", "GLOBAL"), ("GLOBAL VIA Lo Hi", "VIA"),
            ("LineA VIA Lo Hi", "VIA"), ("VIA Lo\nVIANAME Hole", "VIANAME"), ("VIA Lo Hi Extra", "Extra"),
            ("VIANAME 12", "12"), ("VIANAME Lib::", "::"), ("VIA LineA Bad:", ":"),
            ("LineA, LineB", ","), ("LineA [ Fake = 1\n Inner = 2 ]", "["),
            ("DEVICE CELL ChipA", "CELL"), ("DEVICE INDIE Lo Tag", "INDIE"),
            ("DEVICE VIA Lo Hi CELL C1", "VIA"), ("DEVICE Lo VIA Lo CELL C1", "CELL"),
            ("DEVICE Lo VIA Lo Hi VIANAME CutA CELL C1", "VIANAME"),
            ("DEVICE Lo CELL ChipA CELL_LIST GroupA", "CELL_LIST"),
            ("DEVICE Lo CELL_LIST GroupA CELL ChipA", "CELL"),
            ("DEVICE Lo CELL name::", "::"), ("DEVICE Lo CELL Chip*", "*"),
        ):
            with self.subTest(suffix=suffix):
                self.recovery(IGNORE + " " + suffix, site, "\nNextA = COPY X")
        self.recovery(IGNORE + " VIA Lo Lib::", "::", " NextA = COPY X")

    def test_reference_roles(self):
        src = (IGNORE + ' VIA LineA LineB VIANAME Mix::Cut "CutB"\n' + DEVICE + " LineA CELL_LIST GroupA\n"
               + DEVICE + ' LineB CELL Top/Unit-Red "CellB"')
        tree, _ = self.trees(src)
        via, lists, cells = tree.statements
        lower, upper, names = via.arguments[0].arguments
        cell, quoted = cells.arguments[-1].arguments
        self.assertEqual((cell.name, cell.source_text), ("Top/Unit-Red", "Top/Unit-Red"))
        self.assertEqual(list(pex_ign_resistance.fields(via)), [
            ("layer", lower), ("layer", upper), ("literal", names.arguments[0]), ("literal", names.arguments[1])])
        self.assertEqual(list(pex_ign_resistance.fields(cells)), [
            ("layer", cells.arguments[0]), ("literal", cell), ("literal", quoted)])
        roles = annotate_expression_contexts(tree)
        for field in (lower, upper, lists.arguments[0], cells.arguments[0]):
            self.assertEqual(roles.semantic_context_for(field), "layer")
        for field in (names.arguments[1], lists.arguments[-1].arguments[0], quoted):
            self.assertEqual(roles.semantic_context_for(field), "literal")
        for suffix in ("LineA LineB", "INDIE LineA LineB", "VIA LineA LineB VIANAME DropA DropB",
                       "VIANAME PinA VIA LineB LineA", "DEVICE LineA LineB TagA",
                       'DEVICE EXCEPT LineA VIA LineA LineB CELL "Top/*" ChipA'):
            self.check(LAYERS + IGNORE + " " + suffix)
        for suffix in ("INDIE Absent", "VIA Absent LineB", 'VIA LineB Absent VIANAME HoleA',
                       "DEVICE Absent TagA", "DEVICE LineB Absent", "DEVICE LineA VIA LineB Absent CELL ChipA"):
            self.check(LAYERS + IGNORE + " " + suffix, "semantic.reference.undefined", "Absent")
        for suffix in ('""', 'VIA LineB ""', 'VIANAME ""', 'VIA LineA LineB VIANAME ""',
                       'DEVICE "" TagA', 'DEVICE LineA ""', 'DEVICE LineA CELL ""'):
            self.check(LAYERS + IGNORE + " " + suffix, "semantic.directive.invalid_value", '""')

    def test_layout_cell_lists(self):
        use = LAYERS + DEVICE + " LineA CELL_LIST GroupA "
        defined = "\nLAYOUT CELL LIST GroupA ChipA\n"
        self.check(use + '"groupB"' + defined + "LAYOUT CELL LIST GroupB ChipB")
        self.check(use + "MissingA" + defined, "semantic.cell_list.unknown_cell_list", "MissingA")
        self.check(use + '"Group*"' + defined, "semantic.cell_list.list_name", '"Group*"')
        self.check(use + "groupB" + defined + "#IFDEF EnableA\nLAYOUT CELL LIST GroupB ChipB\n#ENDIF",
                   "semantic.cell_list.conditional_cell_list", "groupB", strict=False, severity="warning")

    def test_global_requires_physical_mapping(self):
        mapping = 'PEX MAP SHORT ModelA "lineA" (3)\n'
        guarded = "#IFDEF ChooseA\n" + mapping
        for body in (IGNORE + " GLOBAL LineA", IGNORE + " GLOBAL INDIE LineA",
                     DEVICE + " GLOBAL EXCEPT LineA VIA TagA LineB CELL CellA"):
            src = LAYERS + body + "\n"
            self.check(src + mapping)
            self.check(src + guarded + "#ELSE\n" + mapping + "#ENDIF")
            self.check(src + guarded + "#ENDIF", "semantic.pex.required_mapping", "LineA",
                       strict=False, severity="warning")
        self.check(LAYERS + "PEX MAP LineB LineA (TagA)\n" + IGNORE + " GLOBAL LineB",
                   "semantic.pex.required_mapping", "LineB", strict=False)
        self.check(LAYERS + "PEX MAP ModelA LineA (TagA)\n" + IGNORE + " GLOBAL LineA TagA",
                   "semantic.pex.required_mapping", "TagA")
