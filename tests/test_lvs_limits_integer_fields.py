import unittest

from tests.parser_checks import check_matrix


class LvsLimitsIntegerFieldsTests(unittest.TestCase):
    def test_integer_limits(self):
        rounded = "7.00000000000000001"
        variable = f"VARIABLE Bound {rounded}\n"
        invalid = "semantic.directive.invalid_value"
        cases = []
        for head, minimum, below in (("LVS SIGNATURE MAXIMUM", "1", "0"),
                                     ("LVS PROPERTY RESOLUTION MAXIMUM", "0", "-1")):
            for prefix, field, code in (
                ("", rounded, invalid),
                (variable, "Bound", invalid),
                (variable + "VARIABLE Alias -Bound\n", "-Alias", invalid),
                ("", minimum, None),
                ("", below, invalid),
                ("", "7.25", invalid),
                ("VARIABLE Bound 7.000\n", "Bound", None),
                (variable, "Bound + 1", None),
                ("", "5 / 2", invalid),
                ("", "unknownCount", "semantic.reference.scalar_undefined"),
            ):
                start = prefix + head + " "
                src = start + field
                cases.append((src, [(code, "error", len(start), len(src))] if code else []))
        check_matrix(self, cases, strict=True)
