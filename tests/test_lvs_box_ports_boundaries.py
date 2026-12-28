"""Box-port field continuation and adjacent operation ownership."""

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks


BLACK = "LVS BLACK BOX PORT"
PRESERVE = "LVS PRESERVE BOX PORTS"
BASE = 'LAYER LVS::"Pad Q" 11\nLAYER "Tag Q":YES 12\nLAYER COPY::WireQ 13\nCONNECT 13\n'
PORT = BLACK + ' LVS::"Pad Q" "Tag Q":YES COPY::WireQ'


class LvsBoxPortsBoundaries(CrossParserChecks):
    def test_wrapped_qualifiers(self):
        fields = ('LVS // wrap\r\n::"Pad Q"', '"Tag Q"\n:YES', 'COPY\n::WireQ')
        row = BLACK + " " + " ".join(fields)
        src = BASE + row + " AND 11 13"
        tree, _ = self.trees(src)
        port, operation = tree.statements[-2:]
        self.assertEqual((port.source_text, operation.source_text), (row, "AND 11 13"))
        self.assertEqual([arg.source_text for arg in port.arguments], list(fields))
        self.check(src)

    def test_unterminated_components(self):
        for lead, bad in (("", '"open'), ("11 ", "'open"), ("11 TagQ ", r'"open\"'),
                          ("11 TagQ LibQ::", '"open'), ("11 LibQ\n:", '"open')):
            with self.subTest(lead=lead):
                self.assert_recovery(BLACK + " " + lead + bad, bad, "\n", "LAYER NextQ 14")

    def test_dangling_qualifier_preserves_definition(self):
        for sep in (":", "::"):
            self.assert_recovery(BLACK + " 11 TagQ LibQ\n" + sep, sep, "\n", "NextQ = COPY 11")

    def test_complete_prefix_after_final_field(self):
        for row in (PORT, PRESERVE + " YES\nTRANSFORM // wrap\r\nALSO"):
            for tail in ("AND 11 COPY::WireQ", "NOT INTERACT 11 13", "NOT AREA 11 > 2"):
                with self.subTest(row=row, tail=tail):
                    src = BASE + row + " " + tail
                    tree, _ = self.trees(src)
                    self.assertEqual([n.source_text for n in tree.statements[-2:]], [row, tail])
                    self.check(src)

    def test_postfix_keeps_its_input(self):
        short = BLACK + ' 11 "Tag Q":YES'
        for row in (short, PORT, PRESERVE + " NO", PRESERVE + " YES TRANSFORM ALSO"):
            for tail in ("COPY::WireQ SIZE BY 2", "11 WITH WIDTH > 2", "13 COPY\nLAYER NextQ 14"):
                with self.subTest(row=row, tail=tail):
                    src = BASE + row + "\n" + tail
                    tree, _ = self.trees(src)
                    self.assertEqual(tree.statements[4].source_text, row)
                    self.assertEqual(tree.statements[5].source_text, tail.splitlines()[0])
                    self.check(src, "semantic.directive.missing_argument" if row == short else None, row)

    def test_invalid_option_order_before_operations(self):
        for fields, site in (("YES\nALSO", "ALSO"), ("NO TRANSFORM\nALSO", "TRANSFORM"),
                             ("YES TRANSFORM ALSO\nALSO", "ALSO"), ("YES\nNO", "NO")):
            for tail in ("AND 11 13", "11 AREA > 2", "13 COPY"):
                with self.subTest(fields=fields, tail=tail):
                    self.assert_recovery(PRESERVE + " " + fields, site, " ", tail)

    def test_qualified_words_are_not_options(self):
        for lead, key in (("", "YES"), ("YES ", "TRANSFORM"), ("YES TRANSFORM ", "ALSO")):
            for gap in ("", " // wrap\r\n"):
                with self.subTest(key=key, gap=gap):
                    row = PRESERVE + " " + lead + key + gap + "::FieldQ"
                    self.assert_recovery(row, key, "\n", "LAYER NextQ 14")

    def test_option_word_starts_independent_operation(self):
        row = PRESERVE + " YES"
        for tail in ("ALSO AND 11", "TRANSFORM OR 13", "YES::LeftQ = COPY 13"):
            with self.subTest(tail=tail):
                tree, _ = self.trees(row + "\n" + tail)
                self.assertEqual([n.source_text for n in tree.statements], [row, tail])
        self.assert_recovery(PRESERVE, "YES", "\n", "YES AND 11")

    def assert_recovery(self, row, site, gap, tail):
        src = row + gap + tail
        self.check(src, "validation.parse_error", site)
        tree, _ = parse_with_diagnostics(src)
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (row, tail))
