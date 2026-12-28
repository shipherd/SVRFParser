from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks


class DfmSegmentPrintTests(CrossParserChecks):
    def test_distribute_scalar_round_trip(self):
        for position, fields in (
            ("count", "(distribute)"),
            ("primary", "(DISTRIBUTE) 2"),
            ("gap", "3 (DISTRIBUTE)"),
            ("mode", "3 2 DISTRIBUTE (DISTRIBUTE)"),
            ("signed", "(-DISTRIBUTE)"),
            ("call", "(DISTRIBUTE(1))"),
        ):
            with self.subTest(position=position):
                self.trees(f"X = DFM SEGMENT A {fields}")

    def test_qualified_name_is_not_an_option(self):
        src = "X = DFM SEGMENT A DISTRIBUTE:N"
        tree, _ = self.trees(src)
        self.assertEqual(SvrfPrinter().emit(tree), src)
