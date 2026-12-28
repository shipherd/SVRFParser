"""Whitespace, keyword and statement ownership for LVS device directives."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks


class LvsBoundaryTests(CrossParserChecks):
    def test_comments_between_fields_preserve_names_and_options(self):
        cases = (
            ('LVS DEVICE TYPE RESISTOR pArA "DEV" [ POS = dEv NEG = peRim ] LAYOUT SOURCE',
             "LAYOUT SOURCE", "DEV"),
            ('LVS MAP DEVICE "SOURCE" ( pRoJ ) "LAYOUT" ( "OPEN" ) LAYOUT SOURCE',
             "LAYOUT SOURCE", "SOURCE LAYOUT OPEN"),
            ('LVS FILTER COMPONENTS "SHORT" ( PeRp ) "LAYOUT" PROPERTY "SOURCE" == "OPEN" '
             'SOURCE SHORT "PROPERTY" "COMPONENTS"',
             "COMPONENTS PROPERTY SOURCE SHORT", "SHORT LAYOUT SOURCE OPEN PROPERTY COMPONENTS"),
            ('LVS FILTER UNUSED OPTION AG PROPERTY "DEVICES" >= -2 "PROPERTY" < +5 '
             'LAYOUT SOURCE DEVICES "VARIABLE" ( pRoJ ) "LAYOUT"',
             "AG PROPERTY LAYOUT SOURCE DEVICES", "DEVICES PROPERTY VARIABLE LAYOUT"),
        )
        for row, options, literals in cases:
            baseline = None
            for gap in (" ", "/* SHORT\nSOURCE */", " // OPEN\r\n "):
                with self.subTest(row=row, gap=gap):
                    src = gap.join(row.split())
                    tree, _ = self.trees(src)
                    directive, = tree.statements
                    self.assertEqual(directive.source_text, src)
                    self.assertEqual([a.kind for a in directive.arguments if isinstance(a, ast.GeometryOption)],
                                     options.split())
                    self.assertEqual([n.value for n in directive.walk() if isinstance(n, ast.StringLiteral)],
                                     literals.split())
                    for name in (n for n in directive.walk() if isinstance(n, ast.TraceName)):
                        self.assertEqual(name.name, src[name.start_offset:name.end_offset])
                    if baseline is None:
                        baseline = directive
                    else:
                        self.assertTrue(baseline.structurally_equal(directive))
                    self.check(src)

    def test_following_statement_owns_its_first_word(self):
        prefix = "LAYER Entry 17\nLAYER Lead 18\n"
        for row in (
            'LVS DEVICE TYPE DIODE PeRp "VARIABLE"',
            'LVS MAP DEVICE "DEV"(pRoJ) Other(oldType)',
            'LVS FILTER Ax SHORT PeRp "DEV"',
            'LVS FILTER UNUSED OPTION AG DEVICES pArA "LAYOUT"',
        ):
            isolated, _ = self.trees(row)
            for following, kind in (
                ("VARIABLE Kappa 4", ast.VariableDef),
                ('"SHORT" { COPY Lead }', ast.RuleCheckBlock),
                ("DEV C Entry Lead Lead", ast.Device),
                ("LVS FILTER UNUSED OPTION AB", ast.Directive),
                ("LAYOUT SYSTEM GDSII", ast.Directive),
            ):
                for gap in (" ", " // LAYOUT\r\n"):
                    with self.subTest(row=row, following=following, gap=gap):
                        src = prefix + row + gap + following
                        tree, _ = self.trees(src)
                        first, second = tree.statements[2:]
                        self.assertTrue(isolated.statements[0].structurally_equal(first))
                        self.assertEqual((first.source_text, second.source_text), (row, following))
                        self.assertEqual((first.end_offset, second.start_offset),
                                         (len(prefix + row), len(prefix + row + gap)))
                        self.assertIsInstance(second, kind)
                        self.check(src)

    def test_side_name_needs_quotes_to_complete_short_group(self):
        for gap in (" ", " // SHORT\r\n"):
            with self.subTest(gap=gap):
                group = "SHORT" + gap + "pArA"
                prefix = "LVS FILTER Coil " + group + " "
                quoted = prefix + '"SOURCE"'
                tree, _ = self.trees(quoted)
                _, short = tree.statements[0].arguments
                self.assertEqual([p.source_text for p in short.arguments], ["pArA", '"SOURCE"'])
                self.check(quoted)
                self.check(prefix + "SOURCE", "semantic.lvs_filter.short_size", group)

    def test_required_name_is_not_a_new_command_after_line_break(self):
        # These aliases occupy a required name slot, unlike DEV after a complete list.
        for before, name, after in (
            ("LVS DEVICE TYPE NMOS", "dEv", " LAYOUT"),
            ("LVS MAP DEVICE Part(", "PeRiM", ") Other(B)"),
            ("LVS FILTER Part(", "dEv", ") OPEN"),
            ("LVS FILTER UNUSED OPTION AG DEVICES Part(", "dEv", ")"),
        ):
            inline, _ = self.trees(before + " " + name + after)
            self.assertIn(name, [n.name for n in inline.walk() if isinstance(n, ast.TraceName)])
            for gap in ("\n", " // name\r\n"):
                with self.subTest(before=before, gap=gap):
                    wrapped, _ = self.trees(before + gap + name + after)
                    self.assertTrue(inline.structurally_equal(wrapped))
