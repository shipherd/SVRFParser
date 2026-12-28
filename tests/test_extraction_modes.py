"""Typed extraction switches, neighboring commands and guarded prerequisites."""

import json
import os

from svrf_parser import ast, extraction_modes, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HYPER = "Drc Hyper Connect"
NETLIST = "Perc Netlist"
ANNOTATED = NETLIST + " Layout Annotated"
DEVICES = ("engine::out = DEVICE LAYER gate ANNOTATE [PROPERTY rank rank = 1]\n"
           "LVS ANNOTATE DEVICES engine::out")
PROPERTY = "PERC PROPERTY gate rank"
INITIALIZE = "LVS PROPERTY INITIALIZE gate [PROPERTY rank rank = 2]"
MISSING = "semantic.directive.missing_argument"
DUPLICATE = "semantic.extraction_modes.duplicate"
NEED_DEVICES = "semantic.perc.annotation_devices"
NEED_PROPERTIES = "semantic.perc.annotation_properties"


class ExtractionModeTests(CrossParserChecks):
    def test_typed_options(self):
        for header, values in (("dRc /* split */ Hyper\nConnect", ("yEs", "No", "YeS All")),
                               ("pERC // split\r\nNetlist", ("sOurce", "Layout", "layOUT Annotated"))):
            for value in values:
                with self.subTest(value=value):
                    row = header + " /* mode */\n " + " // option\n ".join(value.split())
                    src = "  " + row + " // end\n"
                    tree, _ = self.trees(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, (HYPER if header.startswith("d") else NETLIST).upper().split())
                    self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, 2+len(row), row))
                    self.assertEqual(list(extraction_modes.fields(node)), [("literal", a) for a in node.arguments])
                    for arg, word in zip(node.arguments, value.split(), strict=True):
                        self.assertIsInstance(arg, ast.GeometryOption)
                        self.assertEqual((arg.kind, arg.arguments), (word.upper(), []))
                        start = src.index(word)
                        self.assertEqual((arg.start_offset, arg.end_offset, arg.source_text),
                                         (start, start+len(word), word))
                    self.check(src + (DEVICES + "\n" + PROPERTY if value.endswith("Annotated") else ""))

    def test_guarded_heads(self):
        for header in (HYPER, NETLIST):
            prefix, last = header.rsplit(" ", 1)
            for suffix in (" = COPY 9", "::pin = COPY 3", " { COPY 8 }"):
                src = header + suffix
                with self.subTest(src=src):
                    self.assertIsNone(match_tokens(list(Lexer(src).tokens()), 0))
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements], [prefix, last+suffix])

    def test_boundaries(self):
        for row in (HYPER + " Yes", HYPER + " Yes All", NETLIST + " Source", NETLIST + " Layout", ANNOTATED):
            for tail in ("Layout Path \"design\"", "Source System Spice", "Path::pin = COPY 3",
                         "Annotated { COPY 4 }", "All::out = COPY 5", "Source::in AND 2",
                         "Connect 1 2", "AND 3 4", "(1 AND 3) AND 2", NETLIST + " Source"):
                with self.subTest(row=row, tail=tail):
                    tree, _ = self.trees(row + " " + tail)
                    self.assertEqual([n.source_text for n in tree.statements], [row, tail])
        for header, tail in ((HYPER, "Yes = COPY 1"), (HYPER, "No::x = COPY 2"), (HYPER, "Connect 2 3"),
                             (NETLIST, "Source { COPY 3 }"), (NETLIST, "Layout::v = COPY 6"),
                             (NETLIST, "Layout System GDS"), (NETLIST, "Source Path \"input\"")):
            src = header + " // next\n " + tail
            with self.subTest(src=src):
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], [header, tail])
                self.check(src, MISSING, header)
        for header in (HYPER, NETLIST):
            self.check(header, MISSING, header)

    def test_layout_mode_before_text_commands(self):
        for first in (NETLIST, "PEX REPORT COUPLING CAPACITANCE Out"):
            for gap in (" ", " // next\r\n\r\n", "\n\n\n"):
                row = first + " LAYOUT"
                for tail in ("TEXT DEPTH 3", "TEXT LAYER 8", "TEXT PRINT USER", "TEXT PRINT MAXIMUM 55"):
                    with self.subTest(first=first, gap=gap, tail=tail):
                        src = row + gap + tail
                        tree, _ = self.trees(src)
                        self.check(src)
                        mode, text = tree.statements
                        self.assertEqual((mode.source_text, text.source_text), (row, tail))
                        self.assertEqual(mode.arguments[-1].kind, "LAYOUT")
                        self.assertEqual(text.start_offset, len(row + gap))
                actual = "LAYOUT" + gap + 'TEXT "marker" 1 2 3'
                src = first + " " + actual
                tree, _ = self.trees(src)
                self.assertEqual([n.source_text for n in tree.statements], [first, actual])
                if first == NETLIST:
                    self.check(src, MISSING, first)
                else:
                    self.check(src)

    def test_incremental_is_independent(self):
        first = HYPER + " Yes All Connect 2 8 DRC Incremental Connect Warning Enable"
        src = first + " DRC Incremental Connect Yes Disconnect"
        tree, _ = self.trees(src)
        _, connect, warning, mode, _ = tree.statements
        self.assertIsInstance(connect, ast.Connect)
        self.assertEqual(warning.keywords, ["DRC", "INCREMENTAL", "CONNECT", "WARNING"])
        self.assertEqual(warning.arguments, ["ENABLE"])
        self.assertEqual(mode.keywords, ["DRC", "INCREMENTAL", "CONNECT", "YES"])
        self.check(src)
        for other in ("", " DRC Incremental Connect No"):
            self.check(first + other + " Disconnect", "semantic.connect.disconnect_inactive", "Disconnect",
                       strict=False, severity="warning")
        mask = "Layout System GDS\n" + first
        self.check(mask + "\nSconnect 2 4")
        self.check(mask + "\nDRC Incremental Connect Yes\nSconnect 2 4",
                   "semantic.connect.incremental_conflict", "Sconnect 2 4")

    def test_bad_switches(self):
        for header, cases in (
            (HYPER, (("All Yes", "All"), ("No All", "All"), ("Yes No", "No"), ("Yes All All", "All"),
                     ('"YES"', '"YES"'), ("Yes::v", "Yes"), ("Yes All::port", "All"), ("Enable", "Enable"),
                     ("Yes -2", "-"), ("Source", "Source"))),
            (NETLIST, (("Annotated Layout", "Annotated"), ("Source Annotated", "Annotated"),
                       ("Layout Source", "Source"), ("Source Source", "Source"), ("Layout All", "All"),
                       ("Layout Annotated Annotated", "Annotated"), ('"Layout"', '"Layout"'),
                       ("Layout::v", "Layout"), ("Layout Annotated::p", "Annotated"), ("Yes", "Yes"))),
        ):
            for tail, site in cases:
                with self.subTest(tail=tail):
                    self.check(header + " " + tail, "validation.parse_error", site)

    def test_recovery(self):
        for row, site in ((HYPER + " No All", "All"), (HYPER + " Yes [inner = 2]", "["),
                          (NETLIST + " Annotated Layout", "Annotated"), (NETLIST + " Layout Source", "Source"),
                          (NETLIST + " Layout Annotated::", "Annotated"), (NETLIST + " Source::tag", "Source")):
            for tail in ("Connect 3 4", "All::out = COPY 7", "Layout System GDS", "1 AND 2", "Source { COPY 1 }"):
                for gap in (" ", "\n"):
                    src = row + gap + tail
                    with self.subTest(src=src):
                        tree, errors = parse_with_diagnostics(src)
                        at = row.index(site)
                        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in errors],
                                         [("parser.parse_error", at, at+len(site))])
                        bad, kept = tree.statements
                        self.assertIsInstance(bad, ast.ErrorNode)
                        self.assertEqual((bad.source_text, kept.source_text), (row, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            root = json.loads(self.native(src, "--ast", "--spans"))
                            self.assertEqual([(n["type"], offsets(n)) for n in root["statements"]],
                                             [("ErrorNode", (0, len(row))),
                                              (type(kept).__name__, (len(row+gap), len(src)))])

    def test_one_setting_per_configuration(self):
        for first, second in ((HYPER + " No", HYPER + " Yes All"), (NETLIST + " Source", NETLIST + " Layout")):
            self.check(first + " " + first, DUPLICATE, first)
            self.check(first + "\n" + second, DUPLICATE, second)
            branches = "#IFDEF Choice\n" + first + "\n#ELSE\n" + second + "\n#ENDIF"
            self.check(branches)
            self.check(branches + "\n" + second, DUPLICATE, second)
            partial = "#IFDEF Choice\n" + first + "\n#ENDIF\n" + second
            self.check(partial, DUPLICATE, second, strict=False, severity="warning")
            self.check(partial, DUPLICATE, second)

    def test_annotation_prerequisites(self):
        at = ANNOTATED.index("Annotated")
        self.check_diagnostics(ANNOTATED, [(code, "error", at, len(ANNOTATED))
                                           for code in (NEED_DEVICES, NEED_PROPERTIES)])
        self.check(DEVICES + "\n" + ANNOTATED, NEED_PROPERTIES, "Annotated")
        self.check(ANNOTATED + "\n" + DEVICES + "\nLVS PROPERTY MAP gate rank tag Layout",
                   NEED_PROPERTIES, "Annotated")
        for declaration in (PROPERTY, INITIALIZE):
            self.check(declaration + "\n" + ANNOTATED, NEED_DEVICES, "Annotated")
            self.check(ANNOTATED + "\n" + DEVICES + "\n" + declaration)
            self.check(declaration + "\n" + DEVICES + "\n" + ANNOTATED)
        first = DEVICES + "\n" + ANNOTATED + "\n#IFDEF Choice\n" + PROPERTY
        self.check(first + "\n#ELSE\n" + INITIALIZE + "\n#ENDIF")
        self.check(first + "\n#ENDIF", NEED_PROPERTIES, "Annotated", strict=False, severity="warning")
        self.check(DEVICES + "\n#IFDEF Choice\n" + ANNOTATED + "\n#ELSE\n" + PROPERTY + "\n#ENDIF",
                   NEED_PROPERTIES, "Annotated")
