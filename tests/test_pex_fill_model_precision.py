"""Exact fill types, scalar evaluation and recovery at the last field."""

from tests.parser_checks import CrossParserChecks, check_matrix


LAYER = "LAYER Rail 8\n"
MODEL = "PEX FILL MODEL Rail .25 .1 .2 "
INVALID = "semantic.directive.invalid_value"


def diagnostic(src, site, code=INVALID, severity="error"):
    start = src.rindex(site)
    return code, severity, start, start + len(site)


class PexFillModelPrecisionTests(CrossParserChecks):
    def test_fill_type(self):
        cases = []
        for field in (
            "9007199254740992.5", "1.00000000000000001", "(99999999999999999e-17)",
            "+ /* sign */ 2.99999999999999999", "(+ // split\n 1.00000000000000001)",
            "+ // split\n (1.00000000000000001)", "- -1.00000000000000001",
            "1e309", "- // split\n 1e-400", "(10 ^ 400)", "1e-300 * 1e-300",
            "-1", "(3 / 2)",
        ):
            src = LAYER + MODEL + field + " PEX FILL MODEL NO"
            cases.append((src, [diagnostic(src, field)]))

        for field in ("0", "- // split\n 0.0", "+ // split\n (20e-1)", "9007199254740993",
                      "(1.5 * 2)", "(1.00000000000000001 + 1)", "1e308"):
            cases.append((LAYER + MODEL + field, []))

        src = LAYER + "PEX FILL MODEL Rail .125 1.00000000000000001 (.3) + // type\n 2"
        cases.append((src, []))
        src = "VARIABLE kindA ENVIRONMENT\n" + LAYER + MODEL + "(kindA + 1)"
        cases.append((src, []))
        src = "VARIABLE kindA 1.5\n" + LAYER + MODEL + "kindA"
        cases.append((src, [diagnostic(src, "kindA")]))
        src = LAYER + MODEL + "missingA"
        cases.append((src, [diagnostic(src, "missingA", "semantic.reference.scalar_undefined", "warning")]))
        src = LAYER + MODEL + "(3 / 0)"
        cases.append((src, [diagnostic(src, "(3 / 0)", "semantic.numeric.domain")]))

        src = (LAYER + "#IFDEF Gate\n" + MODEL + "1.00000000000000001\n"
               "#IFNDEF Gate\n" + MODEL + "1e309\n#ENDIF\n#ENDIF")
        cases.append((src, [diagnostic(src, "1.00000000000000001")]))

        # The next model must still be parsed and checked after a malformed type.
        for field, gap, site in (("+", " // missing\n", "+"), ("(+)", " ", ")"),
                                 ("(3 *)", "\n", ")")):
            bad = MODEL + field
            src = LAYER + bad + gap + MODEL + "-2"
            cases.append((src, sorted([diagnostic(src, site, "parser.parse_error", "warning"),
                                       diagnostic(src, bad, "semantic.error_node"), diagnostic(src, "-2")])))
        check_matrix(self, cases)
