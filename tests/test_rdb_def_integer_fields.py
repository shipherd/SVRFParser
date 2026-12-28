import unittest

from tests.parser_checks import check_matrix


def case(options, site=None, variables="", *, code="semantic.rdb.def_precision", severity="error"):
    src = "LAYER A 1\n" + variables + "R { DFM RDB DEF out.def A LAYERMAP Metal FILL A " + options + " }"
    if site is None:
        return src, []
    start = src.rindex(site)
    return src, [(code, severity, start, start + len(site))]


class RdbDefIntegerFields(unittest.TestCase):
    def test_precisions(self):
        rounded = "7.00000000000000001"
        lef = "100.00000000000000001"
        check_matrix(self, [
            case("OUTPUTDEFPRECISION " + rounded, rounded),
            case("OUTPUTLEFPRECISION +" + lef, "+" + lef),
            case("OUTPUTDEFPRECISION SizeVal", "SizeVal", f"VARIABLE Seed -{rounded}\nVARIABLE SizeVal -Seed\n"),
            case("OUTPUTLEFPRECISION SizeVal", "SizeVal", f"VARIABLE SizeVal {lef}\n"),
            case("OUTPUTDEFPRECISION 7.0 OUTPUTLEFPRECISION 1e2"),
            case("OUTPUTDEFPRECISION 0", "0"),
            case("OUTPUTDEFPRECISION 7.5", "7.5"),
            case("OUTPUTLEFPRECISION 99", "99"),
            case("OUTPUTDEFPRECISION SizeVal", variables=f"VARIABLE SizeVal {rounded} + 0\n"),
            case("OUTPUTDEFPRECISION SizeVal", "SizeVal", "VARIABLE SizeVal 15 / 2\n"),
            case("OUTPUTDEFPRECISION MissingVal", "MissingVal", code="semantic.reference.scalar_undefined",
                 severity="warning"),
            case("DETECTARRAYVIAS YES ARRAYVIASPACING Metal " + rounded + " DIEAREA (0 0) (1.5 2.5)"),
        ])

    def test_compatibility_requires_valid_lef_precision(self):
        options = "VIAMODE NEWLEF OUTPUTDEFPRECISION 400 OUTPUTLEFPRECISION "
        rounded = "1000.00000000000000001"
        check_matrix(self, [
            case(options + rounded, rounded),
            case(options + "SizeVal", "SizeVal", f"VARIABLE SizeVal {rounded}\n"),
            case(options + "SizeVal", "400", "VARIABLE SizeVal 1000\n"),
            case(options + "SizeVal", variables="VARIABLE SizeVal 800\n"),
        ])
