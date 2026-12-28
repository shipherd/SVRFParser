"""XACT net selectors, incompatible modes and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX XACT LEFDEF"
SYNTAX = "validation.parse_error"
CONFLICT = "semantic.pex.xact_lefdef_conflict"


class PexXactLefdefTests(CrossParserChecks):
    def test_modes_selectors_and_spans(self):
        for mode, fields in (
            ("iGnOrE", ("BridgeWire",)),
            ("DiStRiBuTe", ('"Top/Core/Metal[5]"', '"?MiX?"', '"Two Words"', "00", "Deck:9")),
            ("IGNORE", ("Ignore::Tap", 'Layer::"Inner Wire"', '"DISTRIBUTE"', "DistributeA")),
            ("distribute", ('"IGNORE"', "Distribute::Fill", "pRoP", '"?"')),
        ):
            for gap in (" ", " // wrap\r\n  "):
                with self.subTest(mode=mode, gap=gap):
                    body = gap.join(("pex", "xAcT", "lefdef", mode, *fields))
                    src = "  " + body + " // tail"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(body)))
                    option, *nets = node.arguments
                    self.assertIsInstance(option, ast.GeometryOption)
                    self.assertEqual((option.kind, option.arguments, option.source_text), (mode.upper(), [], mode))
                    pos = src.index(mode)
                    self.assertEqual((option.start_offset, option.end_offset), (pos, pos + len(mode)))
                    pos = option.end_offset
                    for net, raw in zip(nets, fields, strict=True):
                        pos += len(gap)
                        self.assertEqual((net.start_offset, net.end_offset), (pos, pos + len(raw)))
                        self.assertEqual(net.source_text, raw)
                        if raw.startswith('"'):
                            self.assertIsInstance(net, ast.StringLiteral)
                            self.assertEqual(net.value, raw[1:-1])
                        else:
                            self.assertIsInstance(net, ast.TraceName)
                            self.assertEqual(net.name, raw)
                        pos += len(raw)

    def test_optional_extraction_context(self):
        row = HEAD + ' IGNORE "Signal?"'
        for exclude in ("PEX EXTRACT EXCLUDE Signal1 Signal2",
                        'PEX EXTRACT EXCLUDE LAYOUTNAMES RECURSIVE "Signal?"',
                        'PEX EXTRACT EXCLUDE SOURCENAMES TOPLEVEL "Signal?"'):
            for first, gap, second in ((exclude, "\n", row), (row, " ", exclude)):
                with self.subTest(exclude=exclude, gap=gap):
                    src = first + gap + second
                    tree, _ = self.trees(src)
                    self.check(src)
                    self.assertEqual([n.source_text for n in tree.statements], [first, second])

    def test_only_opposite_modes_conflict(self):
        for first, second in (("IGNORE", "DISTRIBUTE"), ("DISTRIBUTE", "IGNORE")):
            a = f"{HEAD} {first} Axle RailA"
            b = f'{HEAD} {second} RailB "railA"'
            with self.subTest(first=first):
                src = a + " " + b
                self.trees(src)
                self.check(src, CONFLICT, '"railA"')
                self.check(a + "\n" + a + "\n" + HEAD + " " + second + " RailB")
        self.check(HEAD + ' IGNORE "Tap?"\n' + HEAD + ' DISTRIBUTE "Tap?"', CONFLICT, '"Tap?"')

    def test_conditional_conflicts(self):
        a = HEAD + " IGNORE Bypass"
        b = HEAD + " DISTRIBUTE Bypass"
        src = "#IFDEF OptA\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + b, CONFLICT, "Bypass", strict=False, severity="warning")
        self.check("#IFDEF OptA\n" + a + "\n#ELSE\n" + a + "\n#ENDIF\n" + b, CONFLICT, "Bypass")

    def test_following_statements(self):
        row = HEAD + ' DISTRIBUTE N1 "Sub/N2"'
        for following in ("IGNORE = COPY 1", "Distribute::Kept = COPY 2", "DISTRIBUTE { COPY 1 }",
                          "1 AND 2", "(1) AND 2", "LAYER Kept 7", "PEX XACT FILL IGNORE",
                          HEAD + " IGNORE Other"):
            for gap in (" ", "\n"):
                with self.subTest(following=following, gap=gap):
                    src = row + gap + following
                    tree, _ = self.trees(src)
                    self.check(src)
                    self.assertEqual([n.source_text for n in tree.statements], [row, following])

    def test_invalid_fields(self):
        for tail, site in (
            ("", ""), (" IGNORE", ""), (" DISTRIBUTE", ""),
            (" IGNOREX N1", "IGNOREX"), (" Ignore::Tap N1", "Ignore"), (' "IGNORE" N1', '"IGNORE"'),
            (" IGNORE DISTRIBUTE N1", "DISTRIBUTE"), (" DISTRIBUTE N1\nIGNORE N2", "IGNORE"),
            (" IGNORE NetA iGnOrE", "iGnOrE"), (" IGNORE ?Fill", "?"), (" DISTRIBUTE Rail?", "Rail?"),
            (" DISTRIBUTE N1,N2", ","), (" IGNORE Sig::", "::"), (" IGNORE [ inner = 2 ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, SYNTAX, site)
        for mode in ("IGNORE", "DISTRIBUTE"):
            src = HEAD + " " + mode + ' First "" LastNet'
            self.trees(src)
            self.check(src, "semantic.directive.invalid_value", '""')

    def test_recovery_keeps_valid_statement(self):
        for tail, following, site in (
            ("", "IGNORE = COPY 1", "IGNORE"),
            (" IGNORE", "DISTRIBUTE { COPY 1 }", "DISTRIBUTE"),
            (" DISTRIBUTE", "1 AND 2", "1"),
            (" IGNORE First DISTRIBUTE Second", "LAYER Later 9", "DISTRIBUTE"),
            (" DISTRIBUTE Broken::", "Kept = COPY 1", "::"),
            (" IGNORE Bad:", "LAYER Kept 9", ":"),
            (" IGNORE [ inner = 2 ]", HEAD + " DISTRIBUTE Later", "["),
        ):
            for gap in (" ", "\n"):
                with self.subTest(tail=tail, following=following, gap=gap):
                    row = HEAD + tail
                    src = row + gap + following
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (row, following))
                    pos = src.index(site)
                    self.check_diagnostics(src, [(SYNTAX, "error", pos, pos + len(site))])
                    if os.getenv("SVRF_NATIVE_EXE"):
                        root = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                         [("ErrorNode", (0, len(row))),
                                          (type(kept).__name__, (len(row + gap), len(src)))])
