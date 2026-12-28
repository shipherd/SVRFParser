"""CGATE selectors, coupling choices and configuration conflicts."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX EXTRACT CGATE"
DUPLICATE = "semantic.pex.duplicate_cgate"
SYNTAX = "validation.parse_error"


class PexCgateTests(CrossParserChecks):
    def test_selectors_and_mode_spans(self):
        selectors = ['All::GateX', 'Coupling:8', '"Gate Block"', 'Core::"Gate Y"', '"ALL"']
        for mode in ("ceNter", "gateEnds"):
            gap = " // split\r\n "
            body = gap.join(["pex", "extract", "cGate", *selectors, "CouPling", mode])
            src = "  " + body + " // done"
            tree, _ = self.trees(src)
            self.check(src)
            node, = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, HEAD.split())
            self.assertEqual((node.start_offset, node.end_offset), (2, len(body)+2))
            *names, option = node.arguments
            for field, raw in zip(names, selectors, strict=True):
                self.assertEqual(field.source_text, raw)
                if raw.startswith('"'):
                    self.assertIsInstance(field, ast.StringLiteral)
                    self.assertEqual(field.value, raw[1:-1])
                else:
                    self.assertIsInstance(field, ast.TraceName)
                    self.assertEqual(field.name, raw)
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, option.source_text), ("COUPLING", "CouPling" + gap + mode))
            choice, = option.arguments
            self.assertIsInstance(choice, ast.GeometryOption)
            self.assertEqual((choice.kind, choice.arguments, choice.source_text), (mode.upper(), [], mode))

    def test_defaults_and_duplicates(self):
        default = HEAD + " aLL"
        named = HEAD + ' "ALL" Tx::Top "Inner Gate"'
        for a, b in ((default, named), (named, default)):
            src = a + " " + b
            self.check(src)
            tree, _ = self.trees(src)
            self.assertEqual([n.source_text for n in tree.statements], [a, b])
            option, = tree.statements[int(a != default)].arguments
            self.assertEqual((option.kind, option.arguments, option.source_text), ("ALL", [], "aLL"))
        for selector in ("tx::TOP", '"inner gate"', '"all"'):
            src = named + "\n" + HEAD + " Aux " + selector + " COUPLING CENTER"
            self.check(src, DUPLICATE, selector, strict=False)
        self.check(default + "\n" + HEAD + " ALL COUPLING GATEENDS", DUPLICATE, "ALL")
        self.check(HEAD + ' Aux "aux"', DUPLICATE, '"aux"')
        self.check(HEAD + ' "" COUPLING CENTER', "semantic.directive.invalid_value", '""')

    def test_conditional_overlap(self):
        a = HEAD + " TxA TxB COUPLING CENTER"
        b = HEAD + " txB COUPLING GATEENDS"
        src = "#IFDEF ModeQ\n" + a + "\n#ELSE\n" + b + "\n#ENDIF"
        self.trees(src)
        self.check(src)
        self.check(src + "\n" + b, DUPLICATE, "txB")
        self.check("#IFDEF ModeQ\n" + a + "\n#ENDIF\n" + b, DUPLICATE, "txB",
                   strict=False, severity="warning")

    def test_boundaries(self):
        for selector in ("YES", "ALL", "TxA COUPLING CENTER"):
            body = HEAD + " " + selector
            for following in ("COUPLING = COPY BaseA", "ALL { COPY BaseA }", "GateEnds::Out = COPY BaseA",
                              "BaseA AND BaseB", "AND BaseA BaseB", "(BaseA) AND BaseB", "LAYER NextA 19",
                              'LAYOUT PATH "Runs/Top.gds"', "PEX EXTRACT SINGLE BIN YES", HEAD + " TxB"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        tree, _ = self.trees(body + gap + following)
                        first, kept = tree.statements
                        self.assertEqual((first.source_text, kept.source_text), (body, following))
                        self.assertEqual((first.end_offset, kept.start_offset), (len(body), len(body+gap)))

    def test_false_heads(self):
        for tail in ("CGATEX TxA", '"CGATE" TxA', "CGATE:7", "CGATE::Aux", "CGATE = COPY Base",
                     "CGATE { COPY Base }", "CGATE::Aux = COPY Base"):
            src = "PEX EXTRACT " + tail
            self.assertIsNone(match_tokens(list(Lexer(src).tokens()), 0))
        for following in ("CGATE = COPY Base", "CGATE { COPY Base }", "CGATE::Aux = COPY Base"):
            tree, _ = self.trees("PEX EXTRACT " + following)
            generic, kept = tree.statements
            self.assertEqual((generic.source_text, kept.source_text), ("PEX EXTRACT", following))

    def test_invalid_fields(self):
        for tail, site in (
            ("", ""), (" COUPLING CENTER", "COUPLING"), (" ALL COUPLING", ""),
            (" TxA COUPLING Wrong", "Wrong"), (' TxA COUPLING "CENTER"', '"CENTER"'),
            (" TxA COUPLING CENTER::X", "CENTER"), (" TxA GATEENDS", "GATEENDS"),
            (" ALL TxA", "TxA"), (" TxA ALL", "ALL"), (" ALL ALL", "ALL"),
            (" TxA COUPLING CENTER Extra", "Extra"), (" TxA COUPLING CENTER\nCOUPLING GATEENDS", "COUPLING"),
            (" TxA, TxB", ","), (" 14", "14"), (" (TxA)", "("), (" TxA [ Value = 3 ]", "["),
            (' "TxA', '"TxA'), (" TxA::", "::"),
        ):
            with self.subTest(tail=tail):
                self.check(HEAD + tail, SYNTAX, site)

    def test_recovery(self):
        for suffix, site in (("", None), (" TxA COUPLING", None), (" TxA COUPLING Bad", "Bad"),
                             (" ALL Other", "Other"), (" TxA::", "::"), (" TxA [ Inner = 4 ]", "[")):
            body = HEAD + suffix
            for following in ("CENTER = COPY BaseA", "GuardA { COPY BaseA }", "BaseA AND BaseB",
                              "LAYER NextA 8", HEAD + " TxB"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = body + gap + following
                        pos = body.rindex(site) if site else len(body + gap)
                        stop = pos + len(site or following.split()[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, stop)])
                        tree, diagnostics = parse_with_diagnostics(src)
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (body, following))
                        issue, = diagnostics
                        self.assertEqual((issue.code, issue.start_offset, issue.end_offset),
                                         ("parser.parse_error", pos, stop))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(body))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(body+gap), len(src))))
