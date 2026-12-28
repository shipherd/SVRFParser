"""Literal precision and scalar boundaries in DFM ANALYZE capture fields."""

from tests.parser_checks import CrossParserChecks, check_matrix


_PREFIX = "LAYER W 1\nGrid = DFM ANALYZE W "
_DIMENSION = "semantic.analyze.dimension"


def _finding(src, code, site, severity="error"):
    start = src.rindex(site)
    return code, severity, start, start + len(site)


class AnalyzePrecisionTests(CrossParserChecks):
    def test_capture_dimensions(self):
        cases = []
        for field, value in (
            ("NUMWIN", "9007199254740992.5"),
            ("NUMWIN", ".99999999999999999"),
            ("NUMWIN", "1.00000000000000001"),
            ("NUMWIN", "+ // count\n 200000000000000001e-17"),
            ("NUMWIN", "(- /* sign */ (-2.00000000000000001))"),
            ("NUMWIN", "9" * 320),
            ("NUMWIN", "(+1e400)"),
            ("NUMWIN", "- // count\n 1e400"),
            ("NUMWIN", "1e-400"),
            ("NUMWIN", "-2.5"),
            ("NUMWIN", "(3 / 2)"),
            ("WINDOW", "0.99999999999999999"),
            ("WINDOW", "+ /* size */ (.99999999999999999)"),
            ("WINDOW", "(- (-0099999999999999999E-17))"),
            ("WINDOW", "+\n1e400"),
            ("WINDOW", "(1 / 2)"),
            ("NUMWIN 2 OVERLAP", "1.00000000000000001"),
            ("NUMWIN 2 OVERLAP", "1e-400"),
        ):
            # Parenthesize a signed second value so it isn't binary arithmetic.
            first = ".5" if field.endswith("OVERLAP") else "2"
            for args, site in ((value, value), (f"{first} ({value})", f"({value})")):
                src = _PREFIX + field + " " + args + "\nPRECISION 0"
                cases.append((src, sorted([_finding(src, _DIMENSION, site),
                                           _finding(src, "semantic.directive.invalid_value", "PRECISION 0")])))

        for fields in (
            "NUMWIN 9007199254740993 2.300e1",
            "NUMWIN + // count\n 100e-2 (6 / 2)",
            "WINDOW 1.00000000000000001 1.25 CENTERS .5 STEP .25",
            "WINDOW + /* size */ 000.1e+1 100000000000000001e-17",
            "WINDOW 2.5 NUMWIN 2 OVERLAP .75",
            "NUMWIN + // count\n(2) OVERLAP .99999999999999999",
            "NUMWIN 2 OVERLAP (+ 99999999999999999e-17)",
            "NUMWIN (1.00000000000000001 + 1) WINDOW (3 / 2)",
            "NUMWIN $ROWS WINDOW $SIZE",
        ):
            cases.append((_PREFIX + fields + "\nPRECISION 1000", []))

        src = "VARIABLE N 1.5\n" + _PREFIX + "WINDOW N NUMWIN N"
        cases.append((src, [_finding(src, _DIMENSION, "N")]))
        src = _PREFIX + "NUMWIN Missing"
        cases.append((src, [_finding(src, "semantic.reference.scalar_undefined", "Missing")]))
        check_matrix(self, cases, strict=True)

    def test_missing_value_keeps_following_directive(self):
        cases = []
        for field in ("NUMWIN", "WINDOW"):
            broken = "Grid = DFM ANALYZE W " + field
            src = "LAYER W 1\n" + broken + "\nPRECISION 0"
            cases.append((src, sorted([_finding(src, "semantic.error_node", broken),
                                       _finding(src, "parser.parse_error", "PRECISION", "warning"),
                                       _finding(src, "semantic.directive.invalid_value", "PRECISION 0")])))
        check_matrix(self, cases)
