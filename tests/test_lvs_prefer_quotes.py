"""Quoted net patterns in LVS PREFER NETS."""

from tests.parser_checks import CrossParserChecks


class LvsPreferNetQuotes(CrossParserChecks):
    def test_unclosed_pattern(self):
        for lead, bad in (("", '"rail'), ("first ", "'rail"), ("bank::", '"rail'),
                          ("first ", r'"rail\"')):
            with self.subTest(lead=lead, bad=bad):
                row = "LVS PREFER NETS FILTER " + lead + bad
                self.check(row, "validation.parse_error", bad)
                self.check(row + "\nLAYER NextMetal 37", "validation.parse_error", bad)

    def test_closed_patterns(self):
        src = r'LVS PREFER NETS FILTER "rail\"tap" bank::"rail B" SOURCE'
        tree, _ = self.trees(src)
        group, side = tree.statements[0].arguments
        self.assertEqual([n.source_text for n in group.arguments], [r'"rail\"tap"', 'bank::"rail B"'])
        self.assertEqual(side.kind, "SOURCE")
        self.check(src)
