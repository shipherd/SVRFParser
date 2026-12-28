"""Typed flags, statement ownership and configuration-specific netlist output."""

from itertools import product
import json
import os
from unittest import skipUnless

from svrf_parser import ast, parse, parse_with_diagnostics, pex_netlist_flags
from svrf_parser.exceptions import ParseError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


CONNECTION = "PEX NETLIST CONNECTION SECTION"
UPPERCASE = "PEX NETLIST UPPERCASE"
GROUPS = ("KEYWORDS", "MODELNAMES", "PARAMETERS")
INVALID = "semantic.directive.invalid_value"
SHAPE = "semantic.directive.argument_shape"
FORMAT = "semantic.pex.netlist_flag_format"


class PexNetlistFlagsTests(CrossParserChecks):
    def option(self, node, key, src, start, end):
        self.assertIsInstance(node, ast.GeometryOption)
        self.assertEqual((node.kind, node.source_text), (key, src[start:end]))
        self.assertEqual((node.start_offset, node.end_offset), (start, end))

    def test_connection_switches(self):
        for body in ("nO", "yEs", "Yes /* detail */\n inst_Loc"):
            with self.subTest(body=body):
                prefix = "pex\nnetlist /* split */ connection\nsection // mode\r\n "
                src = prefix + body
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.source_text), (CONNECTION.split(), src))
                words = [body.split()[0]] + (["inst_Loc"] if "inst_Loc" in body else [])
                for field, raw in zip(node.arguments, words, strict=True):
                    start = src.index(raw, len(prefix))
                    self.option(field, raw.upper(), src, start, start + len(raw))
                    self.assertFalse(field.arguments)
                self.assertEqual(list(pex_netlist_flags.fields(node)), [("literal", f) for f in node.arguments])

    def test_all_ordered_subsets_and_selector_spans(self):
        for modes in product((None, "yEs", "nO"), repeat=3):
            if not any(modes):
                continue
            with self.subTest(modes=modes):
                src = "pEx /* gap */ NeTLisT\nupperCase"
                expected = []
                parts = [UPPERCASE]
                for key, mode in zip(GROUPS, modes):
                    if mode:
                        src += "\n  "
                        start = len(src)
                        src += key.lower() + " // selection\r\n    "
                        value = len(src)
                        src += mode
                        expected.append((key, mode.upper(), start, value, len(src)))
                        parts.extend((key, mode.upper()))
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.source_text), (UPPERCASE.split(), src))
                self.assertEqual(SvrfPrinter().emit(tree).strip(), " ".join(parts))
                self.assertEqual(list(pex_netlist_flags.fields(node)), [("literal", f) for f in node.arguments])
                for group, (key, mode, start, value, end) in zip(node.arguments, expected, strict=True):
                    self.option(group, key, src, start, end)
                    switch, = group.arguments
                    self.option(switch, mode, src, value, end)
                    self.assertFalse(switch.arguments)

    def test_retained_semantic_errors(self):
        for row, site in (
            (CONNECTION + " No INST_LOC", "INST_LOC"),
            (CONNECTION + " maybe", "maybe"),
            (UPPERCASE + " KEYWORDS Maybe", "Maybe"),
            (UPPERCASE + " MODELNAMES YES PARAMETERS other", "other"),
            (UPPERCASE + " KEYWORDS YES keywords no", "keywords no"),
            (UPPERCASE + " PARAMETERS NO PARAMETERS NO", "PARAMETERS NO"),
            (UPPERCASE + " MODELNAMES NO KEYWORDS YES", "KEYWORDS YES"),
            (UPPERCASE + " PARAMETERS YES MODELNAMES /* second */ NO", "MODELNAMES /* second */ NO"),
        ):
            with self.subTest(row=row):
                src = row + "\nLAYER NextLayer 4"
                tree, _ = self.trees(src)
                node, layer = tree.statements
                self.assertIsInstance(node, ast.Directive)
                self.assertEqual((node.source_text, layer.name), (row, "NEXTLAYER"))
                self.check(src, INVALID, site)
                self.check(src, INVALID, site, strict=False)

    def test_empty_heads_and_following_statements(self):
        for head in (CONNECTION, UPPERCASE):
            for tail in ("", " YES = COPY 1", " KEYWORDS::rule { COPY 3 }", "\nLAYER Keep 5",
                         " 1 AND 2", "\n(1) OR 2", " // next\n#IFDEF Switch\nCOPY 7\n#ENDIF"):
                with self.subTest(head=head, tail=tail):
                    src = head + tail
                    tree, _ = self.trees(src)
                    node = tree.statements[0]
                    self.assertEqual((node.arguments, node.source_text), ([], head))
                    self.check(src, SHAPE, head)

    def test_statement_boundaries(self):
        for row in (CONNECTION + " YES", CONNECTION + " YES INST_LOC", UPPERCASE + " KEYWORDS NO"):
            for tail in ("LAYER Keep 4", "INST_LOC::test = COPY 1", "PARAMETERS { COPY 2 }",
                         "KEYWORDS::input AND 2", "1 AND 2", "(1 OR 2) AND 3", "AND 1 2",
                         "NOT INSIDE 1 2", "Metal WITH WIDTH < 1", 'Metal NET "signal"',
                         UPPERCASE + " PARAMETERS YES"):
                for gap in (" ", " // split\r\n"):
                    with self.subTest(row=row, tail=tail, gap=gap):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        first, second = tree.statements
                        self.assertEqual((first.source_text, second.source_text), (row, tail))
                        self.assertEqual((first.end_offset, second.start_offset), (len(row), len(row + gap)))

    @skipUnless(os.getenv("SVRF_MANUAL_ROOT"), "SVRF_MANUAL_ROOT is not configured")
    def test_postfix_operands_after_switches(self):
        for head, good, bad in ((CONNECTION, "YES", '"YES"'), (UPPERCASE + " KEYWORDS", "NO", "7")):
            for tail in ("1 AREA < 5", "1 COPY", '1 NET "x"', "1 WITH WIDTH < 5"):
                for gap in (" ", "\n"):
                    with self.subTest(head=head, tail=tail, gap=gap):
                        row = head + " " + good
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        self.check_diagnostics(src, [])
                        self.assertEqual([n.source_text for n in tree.statements], [row, tail])

                        row = head + " " + bad
                        src = row + gap + tail
                        self.check_diagnostics(src, [("validation.parse_error", "error", len(head)+1, len(row))])
                        recovered, _ = parse_with_diagnostics(src)
                        error, kept = recovered.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (row, tail))
                        self.assertTrue(kept.structurally_equal(tree.statements[1]))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                             [("ErrorNode", (0, len(row))),
                                              (type(kept).__name__, (len(row+gap), len(src)))])

    def test_output_filename_does_not_extend_head(self):
        for name in ("Uppercase::Part", "Uppercase/report.out", "Uppercase-extra", '"Uppercase"'):
            with self.subTest(name=name):
                src = "PEX NETLIST " + name + " DSPF LAYOUTNAMES"
                tree, _ = self.trees(src)
                self.check(src)
                node, = tree.statements
                self.assertEqual((node.keywords, node.arguments[0].source_text), (["PEX", "NETLIST"], name))

    def test_malformed_recovery(self):
        for row, token in (
            (CONNECTION + " INST_LOC", "INST_LOC"), (CONNECTION + ' "YES"', '"YES"'),
            (CONNECTION + " YES NO", "NO"), (CONNECTION + " YES INST_LOC INST_LOC", "INST_LOC"),
            (CONNECTION + " Yes::scope", "Yes"), (CONNECTION + " YES (inner = 2)", "("),
            (UPPERCASE + " YES", "YES"), (UPPERCASE + " Unknown YES", "Unknown"),
            (UPPERCASE + " Keywords::Label YES", "Keywords"), (UPPERCASE + " KEYWORDS 1", "1"),
            (UPPERCASE + " KEYWORDS NO, PARAMETERS YES", ","),
            (UPPERCASE + " MODELNAMES [inner = 2]", "["),
            (UPPERCASE + " KEYWORDS PARAMETERS YES", "PARAMETERS"),
            (UPPERCASE + " KEYWORDS yEs::", "yEs"), (UPPERCASE + " PARAMETERS", None),
        ):
            for gap in (" ", "\n"):
                with self.subTest(row=row, gap=gap):
                    tail = "Keep::out = COPY 3"
                    src = row + gap + tail
                    start = row.rindex(token) if token else len(row + gap)
                    end = start + len(token or "Keep")
                    with self.assertRaises(ParseError):
                        parse(src, strict=True)
                    self.check_diagnostics(src, [("validation.parse_error", "error", start, end)])
                    self.check_diagnostics(src, [
                        ("semantic.error_node", "error", 0, len(row)),
                        ("parser.parse_error", "warning", start, end),
                    ], strict=False)
                    tree, _ = parse_with_diagnostics(src)
                    roots = [tree.to_dict()]
                    if os.getenv("SVRF_NATIVE_EXE"):
                        roots.append(json.loads(self.native(src, "--ast", "--spans")))
                    for root in roots:
                        error, kept = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (0, len(row))))
                        self.assertEqual((kept["type"], offsets(kept)), ("LayerAssignment", (len(row + gap), len(src))))
        self.check(UPPERCASE + " MODELNAMES", "validation.parse_error", "")

    def test_output_formats_on_shared_paths(self):
        plain = CONNECTION + " NO"
        detail = CONNECTION + " YES INST_LOC"
        case = UPPERCASE + " KEYWORDS YES"
        dspf = "PEX NETLIST LUMPED Main DSPF LAYOUT"
        spef = "PEX NETLIST Other SPEF LAYOUTNAMES"
        hspice = "PEX NETLIST SIMPLE Small HSPICE SOURCENAMES"
        for row, site, bad in ((plain, plain, hspice), (detail, "INST_LOC", spef), (case, case, spef)):
            with self.subTest(row=row):
                self.check(row + "\n" + bad, FORMAT, site)
                self.check(bad + "\n" + row, FORMAT, site, strict=False)
                self.check(f"{row}\n{bad}\n{dspf}")
                self.check(f"#IFDEF Choice\n{row}\n#ELSE\n{bad}\n#ENDIF")
                self.check(f"{row}\n#IFDEF Choice\n{bad}\n#ELSE\n{dspf}\n#ENDIF",
                           FORMAT, site, strict=False, severity="warning")
        self.check(plain + "\n" + spef)
        self.check(case + "\n" + hspice)
        self.check(case + "\nPEX NETLIST ModelOut SPECTRE LAYOUTNAMES")
        self.check(detail + "\nPEX NETLIST VIRTUAL CONNECT YES")
