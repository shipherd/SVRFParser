"""Typed extraction-mode selectors, statement boundaries and net selection."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, pex_inductance_mode
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


MODE = "PEX INDUCTANCE MODE"
CONTROL = 'PEX XACT CONTROL FILE "CornerGrid.ctl"'
SELECTION = "semantic.pex.inductance_selection"
INCLUDE = "semantic.pex.inductance_include"
SYNTAX = "validation.parse_error"


class PexInductanceModeTests(CrossParserChecks):
    def test_ordered_selectors_and_quoted_patterns(self):
        self.assertEqual(set(pex_inductance_mode.HEADS), {tuple(MODE.split())})
        gap = " // wrap\r\n  "
        names = ['"Arc::Blue/Tile[7]?"', '"NeTs"', '"Rail Mix"']
        for mode in ("LoOp", "pEEC"):
            for origin in ("", "layoutNames", "SourceNames"):
                for scope in ("", "TopLevel", "reCursive"):
                    with self.subTest(mode=mode, origin=origin, scope=scope):
                        options = [s for s in (mode, "nETS", origin, scope) if s]
                        body = gap.join(["pex", "Inductance", "mOde", *options, *names])
                        src = "  " + body + "\n"
                        tree, _ = self.trees(src)
                        self.check(src)
                        node, = tree.statements
                        self.assertIsInstance(node, ast.Directive)
                        self.assertEqual((node.keywords, node.source_text), (MODE.split(), body))
                        self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                        for field, raw in zip(node.arguments, options + names, strict=True):
                            self.assertEqual(field.source_text, raw)
                            if raw in options:
                                self.assertIsInstance(field, ast.GeometryOption)
                                self.assertEqual((field.kind, field.arguments), (raw.upper(), []))
                            else:
                                self.assertIsInstance(field, ast.StringLiteral)
                                self.assertEqual(field.value, raw[1:-1])

    def test_peec_layout_prefix(self):
        src = MODE + ' peec layoutnames\nnets recursive "Coil::Route?"'
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertEqual([a.kind for a in node.arguments[:-1]], ["PEEC", "LAYOUTNAMES", "NETS", "RECURSIVE"])

    def test_qualified_mode_is_a_net_not_a_command(self):
        src = "PEX INDUCTANCE mOde::Tap frequency 925"
        tree, _ = self.trees(src)
        self.check(src)
        node, = tree.statements
        self.assertEqual(node.keywords, ["PEX", "INDUCTANCE"])
        self.assertEqual(node.arguments[0].name, "mOde::Tap")

    def test_neighboring_statements(self):
        for row in ("loop", 'loop nets "Tile"', 'peec nets recursive "Cell:Track"'):
            body = MODE + " " + row
            for tail in ("NETS = COPY 2", "NETS::Keep = COPY 4", '"TileOut" = COPY 3', "LOOP { COPY 2 }",
                         "TOPLEVEL::Block { COPY 3 }", "1 AND 2", "AND 1 2", "(1 OR 2) AND 3", "LAYER Spur 72",
                         "PEX INDUCTANCE FREQUENCY 175", MODE + " LOOP"):
                for gap in (" ", "\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = body + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (body, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(body), len(body+gap)))

    def test_missing_and_malformed_fields(self):
        for tail in ("", " LOOP NETS", " PEEC NETS SOURCENAMES", " LOOP NETS RECURSIVE", " PEEC LAYOUTNAMES"):
            self.check(MODE + tail, SYNTAX, "")
        for fields, site in (
            ("AUTO", "AUTO"), ('"LOOP"', '"LOOP"'), ("LOOP::Tag", "LOOP"), ("LOOP PEEC", "PEEC"),
            ('LOOP "Bundle"', '"Bundle"'), ('LOOP RECURSIVE "Arc"', "RECURSIVE"),
            ("LOOP NETS Bare", "Bare"), ("LOOP NETS 13", "13"), ("LOOP NETS ?", "?"),
            ('LOOP NETS layoutnames::Part "Arc"', "layoutnames"), ('LOOP NETS "Arc"::Top', '"Arc"'),
            ('PEEC NETS RECURSIVE SOURCENAMES "Dot"', "SOURCENAMES"),
            ('PEEC NETS LAYOUTNAMES SOURCENAMES "Dot"', "SOURCENAMES"),
            ('PEEC LAYOUTNAMES NETS LAYOUTNAMES "Dot"', "LAYOUTNAMES"),
            ('LOOP NETS TOPLEVEL RECURSIVE "Dot"', "RECURSIVE"),
            ('LOOP NETS NETS "Dot"', "NETS"), ('LOOP NETS "Dot"\nNETS "Leaf"', "NETS"),
            ('LOOP NETS "Dot"\nBare', "Bare"), ('PEEC NETS "Dot" TOPLEVEL', "TOPLEVEL"),
            ('LOOP NETS "Broken', '"Broken'),
        ):
            with self.subTest(fields=fields):
                self.check(MODE + " " + fields, SYNTAX, site)
        self.check(MODE + ' PEEC NETS "Rim" ""', "semantic.directive.invalid_value", '""')

    def test_recovery_keeps_next_statement(self):
        for fields in ("", " LOOP NETS", " PEEC NETS TOPLEVEL", ' PEEC NETS SOURCENAMES\nLAYOUTNAMES "Lane"',
                       ' LOOP NETS "Lane" extra::LAYER', ' LOOP NETS [ Inner = COPY 9 ]',
                       ' LOOP NETS "Lane"\nRECURSIVE "Lane2"', " LOOP NETS Bad::"):
            bad = MODE + fields
            for gap in (("\n",) if fields.endswith("::") else (" ", "\n")):
                for tail in ("NETS = COPY 1", "LOOP::Keep = COPY 1", "PEEC { COPY 2 }", "LAYER Kept 91"):
                    with self.subTest(fields=fields, gap=gap, tail=tail):
                        src = bad + gap + tail
                        tree, errors = parse_with_diagnostics(src)
                        self.assertEqual([d.code for d in errors], ["parser.parse_error"])
                        roots = [tree.to_dict()]
                        if os.getenv("SVRF_NATIVE_EXE"):
                            roots.append(json.loads(self.native(src, "--ast", "--spans")))
                        for root in roots:
                            failed, kept = root["statements"]
                            self.assertEqual((failed["type"], offsets(failed)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual(offsets(kept), (len(bad+gap), len(src)))

    def test_peec_needs_an_extraction_selection(self):
        row = MODE + " PEEC"
        self.check(row, SELECTION, "PEEC")
        self.check(row + '\nPEX EXTRACT INCLUDE "Ring"', SELECTION, "PEEC")
        self.check(row + '\nPEX XACT CONTROL [\n // EXTRACT_CONTROL {\n NETLIST_CONTROL { MODEL: RC NET: "Core" MODEL: R } ]',
                   SELECTION, "PEEC")
        for control in (CONTROL, 'PEX XACT CONTROL [ EXTRACT_CONTROL { NET: "Route/Inn" MODEL: RCLK } ]'):
            for src in (row + "\n" + control, control + "\n" + row):
                self.trees(src)
                self.check(src)
        branch = "#IFDEF UseGrid\n" + CONTROL
        self.check(branch + "\n#ELSE\n" + row + "\n#ENDIF", SELECTION, "PEEC")
        self.check(branch + "\n" + row + "\n#ENDIF")
        self.check(branch + "\n#ENDIF\n" + row, SELECTION, "PEEC", strict=False, severity="warning")

    def test_patterns_match_the_final_net_name_only(self):
        for include, net, valid in (
            ('"Line?"', "Line", True), ('"L?ne?A"', "LineA", True),
            ('"Line?"', "Tap", False), ('"Line?"', "Block/LineA", False),
            ('"Core/Line?"', "Core/LineA", True), ('"Core/Line?"', "Core/Sub/LineA", False),
            ('RECURSIVE "Line?"', "Block/Sub/LineA", True), ('RECURSIVE "Line?"', "Block/Sub/Tap", False),
            ('RECURSIVE LineA', "Block/Sub/LineA", True), ('SOURCENAMES Other', "LineA", True),
        ):
            with self.subTest(include=include, net=net):
                literal = '"' + net + '"'
                src = "PEX EXTRACT INCLUDE " + include + "\n" + MODE + " PEEC NETS " + literal
                self.check(src, None if valid else INCLUDE, literal)

    def test_explicit_include_lists_combine(self):
        row = MODE + ' PEEC NETS "CoilA" "CoilB"'
        a = 'PEX EXTRACT INCLUDE "CoilA"'
        b = 'PEX EXTRACT INCLUDE "CoilB"'
        self.check(a + "\n" + row, INCLUDE, '"CoilB"')
        self.check(b + "\n" + row + "\n" + a)
        self.check(a + "\n#IFDEF Pair\n" + b + "\n#ENDIF\n" + row,
                   INCLUDE, '"CoilB"', strict=False, severity="warning")
