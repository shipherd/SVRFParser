"""Short case controls, guarded selector ownership and statement boundaries."""

import json
import os

from svrf_parser import ast, parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


HEAD = "LAYOUT PRESERVE"
DUPLICATE = "semantic.layout_preserve_case.duplicate"


class LayoutPreserveCaseTests(CrossParserChecks):
    def test_switches_and_spans(self):
        for selector in ((), ("NeT",), ("pRoPeRtY",)):
            for switch in ("YeS", "nO"):
                with self.subTest(selector=selector, switch=switch):
                    fields = (*selector, "CaSe", switch)
                    src = "layout\npreserve " + " // wrap\r\n  ".join(fields)
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual(node.keywords, HEAD.split())
                    self.assertEqual(node.source_text, src)
                    for field, word in zip(node.arguments, fields, strict=True):
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments), (word.upper(), []))
                        start = src.index(word)
                        self.assertEqual((field.start_offset, field.end_offset), (start, start + len(word)))

    def test_longer_head_keeps_its_list_reference(self):
        first = HEAD + " property case no"
        longer = HEAD + "\nCELL LIST Filters"
        src = first + " " + longer + "\nLAYOUT CELL LIST Filters UnitX\n" + HEAD + " case yes"
        tree, _ = self.trees(src)
        self.check(src)
        prop, keep, _, net = tree.statements
        self.assertEqual(prop.source_text, first)
        self.assertEqual((keep.keywords, keep.source_text), (longer.split()[:-1], longer))
        self.assertEqual(keep.arguments[0].name, "Filters")
        self.assertEqual(net.keywords, HEAD.split())
        self.check(longer, "semantic.cell_list.unknown_cell_list", "Filters")

    def test_one_per_effective_selector(self):
        default, net, prop = (HEAD + tail for tail in (" case no", " Net Case yes", " property Case no"))
        for first, second in ((default, net), (net, default), (default, default), (prop, prop)):
            with self.subTest(first=first, second=second):
                src = first + " " + second
                self.trees(src)
                self.check(src, DUPLICATE, second)
        self.check(prop + " " + net)
        arms = "#IFDEF ROUTE\n" + default + "\n#ELSE\n" + net + "\n#ENDIF\n"
        self.trees(arms)
        self.check(arms + prop)
        self.check(arms + net, DUPLICATE, net)
        partial = "#IFDEF ROUTE\n" + prop + "\n#ENDIF\n" + prop
        self.check(partial, DUPLICATE, prop, strict=False, severity="warning")
        self.check(partial, DUPLICATE, prop)

    def test_adjacent_statements(self):
        stmt = HEAD + " NET\ncase No"
        for following in (" NET = COPY Via", " CASE { COPY Via }", " YES::inner = COPY Via",
                          "\nPROPERTY:rule { COPY Via }", " LAYOUT PRIMARY Core", "\nwire AND Via",
                          "\nNET AREA Via > 3", ' NET Via "Signal"'):
            with self.subTest(following=following):
                tree, _ = self.trees(stmt + following)
                node, kept = tree.statements
                self.assertEqual((node.source_text, kept.source_text), (stmt, following.lstrip()))

    def assert_recovery(self, stmt, following):
        src = stmt + following
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        tree = parse(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertIn("[directive:LAYOUT ->", error.message)
        self.assertEqual((error.source_text, kept.source_text), (stmt, following.lstrip()))
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))

    def test_missing_fields_leave_next_statement(self):
        for tail in ("", " NET", "\nPROPERTY", " case", " property\nCASE"):
            stmt = HEAD + tail
            with self.subTest(tail=tail):
                self.check(stmt, "validation.parse_error", "")
            for following in (" Net = COPY Via", " CASE::wire = COPY Via", "\nYES { COPY Via }",
                              " NO:local = COPY Via", " LAYOUT PRIMARY Core", "\n(1) AND Via",
                              "\nNET AREA Via > 3", '\nNET Via "Signal"', "\nYES AND Via", "\nM1 AND Via"):
                with self.subTest(tail=tail, following=following):
                    self.assert_recovery(stmt, following)

    def test_malformed_clauses(self):
        for tail in ("yes", "net NO", "property net case no", "NET\nPROPERTY\nCASE yes",
                     "net net case yes", "case property yes", "case 1", "case TRUE", 'case "YES"',
                     '"NET" CASE yes', 'net "CASE" no', "NET::scope case no", "case::flag yes",
                     "property case YES:mode", "case No::", "case YES\nNO", "case No\ncase Yes",
                     "case yes NET CASE no", "case yes [bad=2]", "case no\n[bad=2", "property case no extra"):
            with self.subTest(tail=tail):
                self.assert_recovery(HEAD + " " + tail, "\nKeep = COPY Via")
