import unittest

from tests.parser_checks import check_matrix


MAP = "DRC CHECK MAP R "
FRACTION = "7.00000000000000001"
ALIASES = f"VARIABLE raw {FRACTION}\nVARIABLE qty -raw\n"


def invalid(src, site):
    start = src.rindex(site)
    return src, [("semantic.directive.invalid_value", "error", start, start + len(site))]


class MapIntegerFields(unittest.TestCase):
    def test_integer_operands(self):
        cases = []
        for pattern, boundary, outside in (
            ("GDS {} 2 Out", "65535", "65536"),
            ("OASIS 1 {} Out", "4294967295", "4294967296"),
            ("Out AREF Tile 1 2 {}", "1", "0"),
            ("Out MAXIMUM RESULTS {}", "0", "-1"),
            ("Out MAXIMUM VERTICES {}", "4", "3"),
        ):
            for field in (FRACTION, "7.5", outside, "(1e308 * 10)"):
                cases.append(invalid(MAP + pattern.format(field), field))
            cases.append(invalid(ALIASES + MAP + pattern.format("(-qty)"), "(-qty)"))
            cases.append((MAP + pattern.format(boundary), []))
            cases.append(("VARIABLE n 7.00000000000000000\n" + MAP + pattern.format("(n)"), []))
            cases.append((ALIASES + MAP + pattern.format("(-qty + 0)"), []))
            cases.append(("VARIABLE n ENVIRONMENT\n" + MAP + pattern.format("(n)"), []))
        check_matrix(self, cases, strict=True)

    def test_invalid_values_do_not_define_map_policy(self):
        large = "65536.00000000000000001"
        cases = [
            invalid(MAP + f"{large} Out AREF Tile 1 2\nDRC CHECK MAP S GDS 8 Other AREF Tile 1 2", large),
            invalid(ALIASES + MAP + "GDS 1 (-qty) Out AREF Tile 1 2\n"
                    "DRC CHECK MAP S GDS 1 8 Other AREF Tile 1 2", "(-qty)"),
        ]
        for option in ("MAXIMUM RESULTS", "MAXIMUM VERTICES"):
            cases.append(invalid(MAP + f"Out {option} {FRACTION}\n" + MAP + f"Other {option} 8", FRACTION))
        check_matrix(self, cases, strict=True)

    def test_real_fields(self):
        check_matrix(self, [
            (ALIASES + MAP + "Out AREF Tile 1.25 raw MAXIMUM PITCH 0.5 "
             "SUBSTITUTE 0 0 1.25 raw PREC 1.5 MAG raw", []),
            (MAP + f"Out MAGX {FRACTION} MAGY 1.5", []),
            (MAP + "Out MAG (1e308 * 10)", []),
            (f"DRC MAGNIFY RESULTS X 1.5 Y {FRACTION}", []),
        ], strict=True)
