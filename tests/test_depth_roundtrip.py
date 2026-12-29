"""SIZE chains must reparse without spending extra expression frames."""

from svrf_parser import parse
from svrf_parser.exceptions import NestingLimitError
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class SizeDepthRoundTripTests(CrossParserChecks):
    def test_direct_size_boundary(self):
        head = "LAYER A 1\nVARIABLE D 2\nX = "
        for pair in (" BY 1 BY 2", " BY D UNDEROVER BY 3 OVERUNDER"):
            with self.subTest(pair=pair):
                chain = "SIZE " * 254 + "A" + pair * 127
                tree, _ = self.trees(head + chain)
                self.assertEqual(SvrfPrinter().emit(tree), head + chain)
                with self.assertRaises(NestingLimitError):
                    parse(head + "SIZE " + chain + " BY 4", strict=True)

    def test_distance_and_option_ownership(self):
        for expr in ("SIZE (SIZE A BY D BY POLYGON) BY 2 OVERUNDER",
                     "SIZE (SIZE A BY 1 INSIDE OF B STEP 2) BY D OUTSIDE OF C",
                     "SIZE (SIZE (A OR B) BY 1 UNDEROVER) BY 2 OVERUNDER"):
            with self.subTest(expr=expr):
                self.trees("X = " + expr)

    def test_other_operands_stay_grouped(self):
        for expr in ("SIZE (A OR (SIZE B BY 1)) BY 2",
                     "(SIZE SIZE A BY 1 BY 2) AND B",
                     "MAGNIFY (SIZE A BY 1) BY 2"):
            with self.subTest(expr=expr):
                src = "X = " + expr
                tree, _ = self.trees(src)
                self.assertEqual(SvrfPrinter().emit(tree), src)
