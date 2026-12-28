"""Syntax, ownership and recovery for ordered LVS net preferences."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import descendants, offsets


class LvsPreferTests(CrossParserChecks):
    def test_patterns_and_sides(self):
        names = ('MiXeD', '"FILTER"', '"LAYOUT"', '"SOURCE"', '"A B"', '?rail?', 'n?Tap', 'MiXeD')
        for sides in ((), ("LAYOUT",), ("SOURCE",), ("LAYOUT", "SOURCE")):
            with self.subTest(sides=sides):
                src = "lvs prefer nets fIlTeR " + " ".join((*names, *sides))
                tree, _ = self.trees(src)
                directive, = tree.statements
                self.assertIsInstance(directive, ast.Directive)
                self.assertEqual(directive.keywords, ["LVS", "PREFER", "NETS"])
                self.assertEqual(directive.source_text, src)
                group, *tail = directive.arguments
                self.assertIsInstance(group, ast.GeometryOption)
                self.assertEqual(group.kind, "FILTER")
                self.assertEqual(group.source_text, "fIlTeR " + " ".join(names))
                for field, text in zip(group.arguments, names, strict=True):
                    self.assertEqual(field.source_text, text)
                    if text.startswith('"'):
                        self.assertIsInstance(field, ast.StringLiteral)
                        self.assertEqual(field.value, text[1:-1])
                    else:
                        self.assertIsInstance(field, ast.TraceName)
                        self.assertEqual(field.name, text)
                for field, side in zip(tail, sides, strict=True):
                    self.assertIsInstance(field, ast.GeometryOption)
                    self.assertEqual((field.kind, field.source_text, field.arguments), (side, side, []))
                self.check(src)

    def test_order_across_variables_and_statements(self):
        src = ('VARIABLE SupplySet "high?" "low?"\n'
               'LVS PREFER NETS FILTER "First" SupplySet "Last" SOURCE\n'
               'LVS PREFER NETS FILTER SupplySet SupplySet LAYOUT\n'
               'LVS PREFER NETS FILTER "First"')
        tree, _ = self.trees(src)
        variable, *prefs = tree.statements
        self.assertIsInstance(variable, ast.VariableDef)
        self.assertEqual([[n.source_text for n in row.arguments[0].arguments] for row in prefs],
                         [['"First"', 'SupplySet', '"Last"'], ['SupplySet', 'SupplySet'], ['"First"']])
        self.check(src)

    def test_wrapped_fields(self):
        parts = 'LVS PREFER NETS FILTER NetSet "?" "layOut" LAYOUT SOURCE'.split()
        for gap in ("/* SOURCE\n*/", " // FILTER\r\n "):
            with self.subTest(gap=gap):
                src = gap.join(parts)
                tree, _ = self.trees(src)
                row, = tree.statements
                self.assertEqual(row.source_text, src)
                group, layout, source = row.arguments
                self.assertEqual(group.source_text, gap.join(parts[3:7]))
                self.assertEqual([x.source_text for x in group.arguments], parts[4:7])
                self.assertEqual([layout.source_text, source.source_text], parts[7:])
                self.check(src)

    def test_statement_boundaries(self):
        prefix = "LAYER First 8\nLAYER Second 9\n"
        for gap in (" ", " // SOURCE\r\n"):
            for tail, following in (
                ("", "LAYOUT SYSTEM GDSII"), ("", "SOURCE PRIMARY Top"),
                (" LAYOUT", "SOURCE PRIMARY Top"), (" SOURCE", 'LAYOUT PATH "demo"'),
                ("", "LVS FILTER Coil SHORT"), ("", "LVS PREFER PORT NETS YES"),
                ("", "Out = COPY First"), ("", '"SOURCE" { COPY First }'),
                (" SOURCE", '"Other" = COPY First'), (" LAYOUT SOURCE", '"Next" { COPY First }'),
                (" LAYOUT", "First AND Second"),
                ("", "First AND Second"), ("", 'VARIABLE Colors "red" "green"'),
            ):
                with self.subTest(gap=gap, tail=tail, following=following):
                    row = 'LVS PREFER NETS FILTER Mixed "layer"' + tail
                    src = prefix + row + gap + following
                    tree, _ = self.trees(src)
                    first, second = tree.statements[2:]
                    self.assertEqual((first.source_text, second.source_text), (row, following))
                    self.assertEqual((first.end_offset, second.start_offset),
                                     (len(prefix + row), len(prefix + row + gap)))
                    self.check(src)

    def test_invalid_fields(self):
        for tail, site in (
            ("", ""), ("NetA", "NetA"), ('"FILTER" rail', '"FILTER"'), ("FILTER", ""),
            ("FILTER LAYOUT", "LAYOUT"), ("FILTER SOURCE", "SOURCE"), ("FILTER 23", "23"),
            ("FILTER rail FILTER other", "FILTER"), ("FILTER rail SOURCE LAYOUT", "LAYOUT"),
            ("FILTER rail LAYOUT LAYOUT", "LAYOUT"), ("FILTER rail SOURCE SOURCE", "SOURCE"),
            ("FILTER rail LAYOUT extra", "extra"), ('FILTER rail SOURCE "late"', '"late"'),
            ('FILTER rail SOURCE\n"late?"', '"late?"'),
            ("FILTER rail LAYOUT // end of list\r\nOtherSet", "OtherSet"),
            ('FILTER rail LAYOUT SOURCE\n"LAYOUT"', '"LAYOUT"'),
            ("FILTER rail >= 4", ">="), ("FILTER rail [ a = b ]", "["),
        ):
            with self.subTest(tail=tail):
                self.check(("LVS PREFER NETS " + tail).rstrip(), "validation.parse_error", site)
        self.check('LVS PREFER NETS FILTER good "" SOURCE', "semantic.directive.invalid_value", '""')

    def test_recovery_keeps_next_statement(self):
        for tail, token, following in (
            ("", "SOURCE", "SOURCE PRIMARY Top"),
            ("\nLAYOUT", "LAYOUT", "LAYER Keep 7"),
            (" rail\nSOURCE\nLAYOUT", "LAYOUT", "Next = COPY Base"),
            (' rail SOURCE\n"late?"', '"late?"', "LVS PREFER PORT NETS NO"),
            (" rail LAYOUT\n?late SOURCE", "?", "LAYER Keep 7"),
            (" rail [ a = b ]", "[", "LVS PREFER PORT NETS YES"),
        ):
            for gap in (" ", "\r\n"):
                with self.subTest(tail=tail, gap=gap):
                    before = "LVS PREFER NETS FILTER" + tail
                    src = before + gap + following
                    start = src.index(token)
                    tree, errors = parse_with_diagnostics(src)
                    fault, = errors
                    self.assertEqual((fault.code, fault.start_offset, fault.end_offset),
                                     ("parser.parse_error", start, start + len(token)))
                    bad, kept = tree.statements
                    self.assertIsInstance(bad, ast.ErrorNode)
                    self.assertEqual((bad.source_text, kept.source_text), (before, following))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        native = json.loads(self.native(src, "--ast", "--spans"))
                        self.assertEqual([(n["type"], offsets(n)) for n in descendants(native)],
                                         [(n["type"], offsets(n)) for n in descendants(tree.to_dict())])
                        self.assertEqual(json.loads(self.native(src, "--ast")), tree.to_dict(False))
                        diag, = json.loads(self.native(src, "--diagnostics"))
                        self.assertEqual((diag["code"], diag["start_offset"], diag["end_offset"]),
                                         (fault.code, start, start + len(token)))

    def test_port_nets_closed_form(self):
        for choice in ("yes", "No"):
            src = "LVS PREFER PORT NETS\n" + choice
            with self.subTest(choice=choice):
                tree, _ = self.trees(src)
                row, = tree.statements
                self.assertEqual(row.keywords, ["LVS", "PREFER", "PORT", "NETS"])
                self.assertEqual(row.arguments, [choice.upper()])
                self.assertEqual(row.source_text, src)
                self.check(src)
        for tail, code in (("", "missing_argument"), ("true", "invalid_value"),
                           ('"YES"', "invalid_value"), ("YES NO", "argument_shape")):
            with self.subTest(tail=tail):
                src = ("LVS PREFER PORT NETS " + tail).rstrip()
                self.check(src, "semantic.directive." + code, src)
