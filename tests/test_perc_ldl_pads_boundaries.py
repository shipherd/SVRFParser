"""Layer selectors and statement ownership at PERC LDL pad boundaries."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.test_perc_ldl_pads import DISTRIBUTE, INVALID, PAIR, PEX


class PercLdlPadBoundaryTests(CrossParserChecks):
    def test_wrapped_names_and_quoted_selectors(self):
        first = 'aLl // qualifier\r\n ::"Top Pad"\n :7'
        second = 'layer\n ::"Lower Pad"'
        src = (f'{DISTRIBUTE} {first}\n{DISTRIBUTE} "All"\n{DISTRIBUTE} ALL\n'
               f'{PEX} {second}\n "Pad?*" {first}\n{PAIR} {first}\n {second}\n'
               'LAYER all::"Top Pad":7 1\nLAYER "All" 2\nLAYER layer::"Lower Pad" 3')
        tree, _ = self.trees(src)
        self.check(src)
        qualified, quoted, option, pads, pair = tree.statements[:5]
        self.assertIsInstance(quoted.arguments[0], ast.StringLiteral)
        self.assertIsInstance(option.arguments[0], ast.GeometryOption)
        self.assertEqual([arg.source_text for arg in pads.arguments], [second, '"Pad?*"', first])
        self.assertEqual([arg.source_text for arg in pair.arguments], [first, second])
        self.assertEqual([arg.name for arg in pair.arguments], ["ALL::Top Pad:7", "LAYER::Lower Pad"])
        self.assertEqual(qualified.arguments[0].name, pair.arguments[0].name)

    def test_mask_name_and_following_statements(self):
        tail = 'MASK SVDB DIRECTORY "out"'
        assignment = 'layer\n ::"Result" = COPY mask'
        src = (f'LAYER mask 5\n{DISTRIBUTE} mask\n{PEX} mask\n{tail}\n'
               f'{PAIR} mask "ALL"\n{assignment}')
        tree, _ = self.trees(src)
        self.check(src)
        _, single, pads, directory, pair, kept = tree.statements
        for node in (single, pads, pair):
            self.assertEqual(node.arguments[0].name, "MASK")
        self.assertEqual((kept.source_text, directory.source_text), (assignment, tail))

    def test_wrapped_name_before_prefix_or_infix(self):
        name = "layer\n::Left"
        src = (f"LAYER layer::Left 1\nLAYER Wire 2\n{DISTRIBUTE} {name} AND Wire Wire\n"
               f"{DISTRIBUTE} ALL {name} AND Wire")
        tree, _ = self.trees(src)
        self.check(src)
        _, _, single, prefix, option, infix = tree.statements
        self.assertEqual((single.arguments[0].source_text, prefix.source_text), (name, "AND Wire Wire"))
        self.assertEqual((option.source_text, infix.source_text), (DISTRIBUTE + " ALL", name + " AND Wire"))

    def assert_recovery(self, row, token, tail, gap=" "):
        src = row + gap + tail
        start = row.rindex(token)
        self.check_diagnostics(src, [("validation.parse_error", "error", start, start+len(token))])
        tree, _ = parse_with_diagnostics(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))

    def test_invalid_selectors_do_not_absorb_next_statement(self):
        for row, token in ((DISTRIBUTE + ' ALL\n layer\n::"Pad"', "layer"),
                           (DISTRIBUTE + ' "All"\n ALL', "ALL"),
                           (DISTRIBUTE + ' ALL mask', "mask"),
                           (PAIR + ' A B\n mask', "mask"),
                           (PAIR + ' A B (COPY A)', "("),
                           (PEX + ' Top::', "::"),
                           (PAIR + ' Top\n ::Mid:', ":"),
                           (PAIR + ' Top\n ::"" Pad', '""'),
                           (PEX + ' ""::Pad', '""')):
            with self.subTest(row=row):
                self.assert_recovery(row, token, "LAYER Kept 4")
        self.assert_recovery(PEX + ' Top\n ::"Unclosed', '"Unclosed', "LAYER Kept 4", "\n")

    def test_dangling_qualifier_before_definition(self):
        for tail in ('Next = COPY 1', '"Next" { COPY 1 }'):
            with self.subTest(tail=tail):
                self.assert_recovery(DISTRIBUTE + " ALL::", "::", tail)

    def test_partial_patterns_are_not_quoted_pex_patterns(self):
        for command in (DISTRIBUTE, PEX, PAIR + " ProbeA"):
            field = 'Top\n ::"Pad?"'
            self.check(command + " " + field, INVALID, field)
