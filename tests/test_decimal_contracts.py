"""Exact source decimals versus computed database distances."""

from decimal import Decimal
from fractions import Fraction

from tests.parser_checks import CrossParserChecks, check_matrix


SIZE = "semantic.size.precision"
NUMBER = "semantic.dfm_assert.number"
BY = "X = SIZE 1 BY "
GRID = "DFM ASSERT NUMBER [GRID] "
INTEGER = "DFM ASSERT NUMBER [INTEGER] "


def case(prefix, text, code=None, suffix=""):
    start = len(prefix)
    errors = [(code, "error", start, start + len(text))] if code else []
    return prefix + text + suffix, errors


class DecimalContracts(CrossParserChecks):
    def test_default_grid_both_rounding_directions(self):
        cases = [case(BY, text) for text in (
            "131072.001", "-131072.001", "131072001e-3", "(+0.123000)", "0", "-.001", "1e305")]
        cases.extend(case(BY, text, SIZE) for text in (
            "0.00100000000000000001", "-0.00099999999999999999", "(+1.00000000000000001e-3)",
            "-(100000000000000001e-20)", "9007199254740992.0001"))
        check_matrix(self, cases, strict=True)

    def test_all_grid_roles_and_signed_macro_argument(self):
        bad = "0.12500000000000000001"
        macro = "DMACRO CheckQ N { DFM ASSERT NUMBER [GRID] (-N) }\nCMACRO CheckQ "
        directional = "X = OFFGRID DIRECTIONAL 1 INSIDE OF LAYER 2 LEFT "
        cases = [
            case(BY + "1 INSIDE OF 2 STEP ", bad, SIZE),
            case("X = DEANGLE 1 ", bad, "semantic.deangle.precision"),
            case(directional, bad, "semantic.directional_grid.precision", " 0"),
            case(directional + "1 ", bad, "semantic.directional_grid.precision"),
            case(GRID, bad, NUMBER),
            case(macro, "(" + bad + ")", NUMBER),
            case(macro.replace("-N", "N + 0"), bad),
            case("X = MAGNIFY 1 BY ", bad),
        ]
        check_matrix(self, cases, strict=True)

    def test_precision_is_an_exact_scale_or_ratio(self):
        cases = []
        for fields in ("3 10", "8", "2.50", "1.25e+1", "1.00000000000000001",
                       "100000000000000000003 10", "10 100000000000000000003", "3e2 1e3"):
            values = [Fraction(x) for x in fields.split()]
            scale = values[-1] if len(values) == 1 else values[1] / values[0]
            for text in ("0", ".3", "0.30000000000000000001", ".125", "-.4", "1",
                         "3", "10", "10000000000000000000.3", "8.00000000000000001e-2"):
                off = (Fraction(text) * scale).denominator != 1
                cases.append(case("PRECISION " + fields + "\n" + BY, text, SIZE if off else None))
        check_matrix(self, cases, strict=True)

    def test_branch_consensus_uses_the_unrounded_scale(self):
        branches = "#IFDEF FlagQ\nPRECISION {}\n#ELSE\nPRECISION {}\n#ENDIF\n"
        bad = "0.30000000000000000001"
        check_matrix(self, [
            case(branches.format("3 10", "6 20") + BY, bad, SIZE),
            case(branches.format("2 5", "2.5") + BY, "0.40000000000000000001", SIZE),
            case(branches.format("1", "1.00000000000000001") + BY, ".5"),
            case("PRECISION 3 10\n" + BY, "0.3"),
            case(BY, bad, SIZE, "\nPRECISION 3 10"),
        ], strict=True)

    def test_equal_ratios_with_different_binary64_quotients(self):
        branches = "#IFDEF FlagQ\nPRECISION {}\n#ELSE\nPRECISION {}\n#ENDIF\n"
        denominator = 2**53 + 1
        triple = f"{denominator} {3 * denominator}"
        default = f"{denominator} {1000 * denominator}"
        check_matrix(self, [
            case(branches.format("3", triple) + BY, ".5", SIZE),
            case(branches.format(triple, "3") + BY, ".5", SIZE),
            case(branches.format(triple, "3") + BY, "1"),
            case(f"#IFDEF FlagQ\nPRECISION {default}\n#ENDIF\n" + BY, ".0001", SIZE),
        ], strict=True)

    def test_computed_values_retain_numeric_evaluator_rules(self):
        bad = "0.00100000000000000001"
        check_matrix(self, [
            case(BY, "(" + bad + " + 0)"),
            case(BY, "(0.1 + 0.2)"),
            case(GRID, "ABS(-" + bad + ")"),
            case(BY, "(1 / 3)", SIZE),
            case(INTEGER, "(1.00000000000000001 + 0)"),
            case("VARIABLE DQ ENVIRONMENT\n" + BY, "DQ"),
            case("VARIABLE PQ ENVIRONMENT\nPRECISION PQ\n" + BY, bad),
        ], strict=True)

    def test_integer_exponents_and_long_zero_runs(self):
        zeros = "0" * 5000
        check_matrix(self, [
            case(INTEGER, "-100000000000000001e-17", NUMBER),
            case(INTEGER, "+(120.0e-1)"),
            case(INTEGER, "0e-" + "9" * 100),
            case(INTEGER, "2." + zeros + "1", NUMBER),
            case(BY, "100" + zeros + "e-5005"),
            case(BY, "0.001" + zeros + "1", SIZE),
            case(BY, "1e-" + zeros + "3"),
        ], strict=True)

    def test_exponent_cancellation_before_binary64_conversion(self):
        zeros = "0" * 5201
        ratio = "PRECISION 3 10\n" + BY
        check_matrix(self, [
            case(f"PRECISION 3{zeros}e-5201 10\n" + BY, ".3"),
            case(f"PRECISION 0.{zeros}3E+5202 10\n" + BY, ".3"),
            case(ratio, f"1{zeros}e-5201", SIZE),
            case(ratio, f"-0.{zeros}1E+5202", SIZE),
            case(ratio, f"1{zeros}1e-5202", SIZE),
        ], strict=True)

    def test_long_significands_and_scale_exponents(self):
        tail = "." + "0" * 2000 + "1"
        cases = [
            case("PRECISION 10\n" + BY, "10" + tail, SIZE),
            case("PRECISION 3 3000\n" + BY, "-10" + tail, SIZE),
            case("PRECISION 8\n" + BY, "1" + tail + "e+2", SIZE),
            case("PRECISION 1.25e-1\n" + BY, "-8" + tail, SIZE),
            case("PRECISION 1 17e+307\n" + BY, "1" + tail + "e-307", SIZE),
            case("PRECISION 3 3000\n" + BY, "0." + "0" * 2000),
        ]
        # A wide fractional scale CAN supply all missing factors:
        # (2**2200 * 10**-663) * (5**2200 * 10**-1537) is exactly one.
        cases.append(case(f"PRECISION {Decimal(2**2200)}e-663\n" + BY, f"-{Decimal(5**2200)}e-1537"))
        check_matrix(self, cases, strict=True)
