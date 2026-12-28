"""LVS ERC device selection, recovery and guarded overlap checks."""

import json
import os

from svrf_parser import ast, parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


RECON = "LVS RECON ERC SELECT DEVICE"
ALIAS = "LVS ERC SELECT DEVICE"
DUPLICATE = "semantic.lvs_select_devices.duplicate"
REDUNDANT = "semantic.lvs_select_devices.redundant"


class LvsSelectDevicesTests(CrossParserChecks):
    def test_selectors_and_spans(self):
        for head in (RECON, ALIAS):
            with self.subTest(head=head):
                prefix = " /* gap */\n".join(head.lower().split())
                quoted = '"Unit A" ( "Slim Case" )'
                scoped = 'RES::Mixed(\nLayer\n)'
                wrapped = 'Body:\nD (gate::"Fast A")'
                src = f"{prefix} mOs {quoted} // comment\r\n {scoped} Q\n{wrapped}"
                self.check(src)
                tree, _ = self.trees(src)
                node, = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual(node.keywords, head.split())
                self.assertEqual(node.source_text, src)
                group, first, second, third, last = node.arguments
                self.assertIsInstance(group, ast.GeometryOption)
                self.assertEqual((group.kind, group.arguments, group.source_text), ("MOS", [], "mOs"))
                for item, text in zip(node.arguments[1:], (quoted, scoped, "Q", wrapped), strict=True):
                    self.assertIsInstance(item, ast.DeviceSelector)
                    self.assertEqual(item.source_text, text)
                    self.assertEqual((item.start_offset, item.end_offset), (src.index(text), src.index(text)+len(text)))
                self.assertEqual(first.component_type.value, "Unit A")
                self.assertEqual(first.component_subtype.value, "Slim Case")
                self.assertEqual(first.component_subtype.source_text, '"Slim Case"')
                self.assertEqual(second.component_type.name, "RES::Mixed")
                self.assertEqual(second.component_subtype.name, "Layer")
                self.assertEqual(third.component_type.name, "Q")
                self.assertIsNone(third.component_subtype)
                self.assertEqual((last.component_type.name, last.component_type.source_text), ("Body:D", "Body:\nD"))
                self.assertEqual(last.component_subtype.name, 'gate::"Fast A"')

    def test_adjacent_statements(self):
        layers = "LAYER Base 5\nLAYER Lid 6\n"
        for row in (RECON + " res", ALIAS + " Coil(Thin)"):
            for gap in (" ", " // end\r\n"):
                for following in ("MOS = COPY Base", "layout::Keep = COPY Base", '"Pick" { COPY Base }',
                                  "Base AND Lid", "LAYER Keep 7", "ERC SELECT CHECK CheckA", ALIAS + " DiodeP"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = layers + row + gap + following
                        self.check(src)
                        tree, _ = self.trees(src)
                        first, second = tree.statements[2:]
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(layers+row), len(layers+row+gap)))

    def test_missing_and_empty(self):
        for head in (RECON, ALIAS):
            for suffix in ("", " LAYER Keep 7", "\nERC SELECT CHECK Pick", " RES::Keep = COPY 5"):
                with self.subTest(head=head, suffix=suffix):
                    tree, _ = self.trees(head + suffix)
                    self.assertEqual(tree.statements[0].source_text, head)
                    self.assertEqual(tree.statements[0].arguments, [])
                    self.check(head + suffix, "semantic.directive.missing_argument", head)
            for suffix in (' ""', ' Switch("")'):
                self.trees(head + suffix)
                self.check(head + suffix, "semantic.directive.invalid_value", '""')

    def test_bad_selectors(self):
        for tail, token in (("9", "9"), ("Q(7)", "7"), ("Q()", ")"), ("Q(a b)", "b"),
                            ("MOS(heavy)", "("), ("Q(a)(b)", "("), ("Q(a", ""),
                            ("Q(),D", ")"), ("(orphan)", "("), ("Q(a::)", "a"),
                            ("MOS::", "MOS"), ("RES\n:", "RES"), ("Layout::", "Layout")):
            with self.subTest(tail=tail):
                src = RECON + " " + tail
                self.check(src, "validation.parse_error", token)
                with self.assertRaises(ParseError):
                    parse(src, strict=True)

    def test_recover_next_statement(self):
        for tail, site in (("C(\n)\nRES", ")"), ("Q(a,\nb)", ","), ("MOS(\nheavy\n)", "("),
                           ("Q[pin=gate]", "["), ("Q(\nWide", None), ("Switch (", None)):
            for gap in (" ", "\n"):
                for following in ("MOS::Keep = COPY Base", "LAYER Keep 9", "Keep { COPY Base }", RECON + " D"):
                    with self.subTest(tail=tail, gap=gap, following=following):
                        bad = ALIAS + " " + tail
                        src = bad + gap + following
                        pos = bad.index(site) if site else len(bad + gap)
                        stop = pos + len(site or following.split(":")[0].split()[0])
                        self.check_diagnostics(src, [("validation.parse_error", "error", pos, stop)])
                        tree, warnings = parse_with_diagnostics(src)
                        warning, = warnings
                        self.assertEqual((warning.start_offset, warning.end_offset), (pos, stop))
                        err, kept = tree.statements
                        self.assertIsInstance(err, ast.ErrorNode)
                        self.assertEqual((err.source_text, kept.source_text), (bad, following))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            err, kept = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((err["type"], offsets(err)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual(offsets(kept), (len(bad+gap), len(src)))

    def test_duplicates_and_coverage(self):
        self.check(RECON + ' Coil(A) Coil(B) "MOS" MOS::Thin RES')
        for old, new in (("Wire(A)", "wire(a)"), ("MOS", "mos"), ("RES", "RES"), ('"Coil"', "Coil")):
            for separator in (" ", "\n" + ALIAS + " "):
                src = RECON + " " + old + separator + new
                self.check(src, DUPLICATE, new, strict=False)
        for broad, narrow in (("MOS", "LDDP(Tiny)"), ("MOS", "ME"), ("RES", "R(High)"), ("Coil", "Coil(Helix)")):
            for old, new in ((broad, narrow), (narrow, broad)):
                src = ALIAS + " " + old + "\n" + RECON + " " + new
                self.check(src, REDUNDANT, new, strict=False, severity="warning")
                self.check(src, REDUNDANT, new)

    def test_guards(self):
        first, second = RECON + " Coil(Blue)", ALIAS + " Coil(Blue)"
        disjoint = f"#IFDEF ENABLE\n{first}\n#ELSE\n{second}\n#ENDIF"
        self.check(disjoint)
        self.check(disjoint + "\n" + first, DUPLICATE, "Coil(Blue)", strict=False)
        possible = f"#IFDEF ENABLE\n{first}\n#ENDIF\n{second}"
        self.check(possible, DUPLICATE, "Coil(Blue)", strict=False, severity="warning")
        self.check(possible, DUPLICATE, "Coil(Blue)")
