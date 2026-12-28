from tests.parser_checks import CrossParserChecks


LAYERS = 'LAYER a 31\nLAYER b 32\nLAYER "AND" 33\n'


class TouchEdgeBoundaries(CrossParserChecks):
    def test_adjacent_infix_check(self):
        for first in ("a NOT TOUCH EDGE b", "NOT TOUCH EDGE a b ENDPOINT ONLY"):
            for layer in ('"AND"', "31", "(LENGTH a > 0)"):
                with self.subTest(first=first, layer=layer):
                    second = layer + " NOT TOUCH EDGE b"
                    src = LAYERS + "rule { " + first + " " + second + " }"
                    self.check(src)
                    tree, _ = self.trees(src)
                    left, right = tree.statements[-1].body
                    self.assertEqual((left.source_text, right.source_text), (first, second))
                    self.assertEqual((right.op, right.left.source_text), ("NOT TOUCH EDGE", layer))

    def test_unclaimed_extra_operand(self):
        for tail, site in (("31 COPY b", "31"), ('"AND"', '"AND"'), ("(COPY a)", "(")):
            with self.subTest(tail=tail):
                self.check(LAYERS + "rule { a NOT TOUCH EDGE b " + tail + " }",
                           "validation.parse_error", site)
