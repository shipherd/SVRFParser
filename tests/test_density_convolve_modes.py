"""Synthetic DENSITY CONVOLVE boundary mode cases."""
from tests.parser_checks import CrossParserChecks, check_matrix


class DensityConvolveModes(CrossParserChecks):
    def test_boundary_modes_are_mutually_exclusive(self):
        head = "A = DENSITY CONVOLVE 7 > 0 "
        conflict = "semantic.density.option_conflict"
        cases = [
            (head+"WINDOW 8 FILE K", []),
            (head+"WINDOW 8 TRUNCATE FILE K", []),
            (head+"WINDOW 8 WRAP FILE K", []),
            (head+"WINDOW 8 TRUNCATE WRAP FILE K", [(conflict, "error", 45, 49)]),
            (head+"WINDOW 8 WRAP TRUNCATE FILE K", [(conflict, "error", 41, 49)]),
            (head+"TRUNCATE WINDOW 8 WRAP FILE K", [(conflict, "error", 45, 49)]),
        ]
        for strict in (False, True):
            with self.subTest(strict=strict):
                check_matrix(self, cases, strict=strict)
