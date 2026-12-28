"""Exact MAXIMUM counts and statement boundaries for voltage checks."""

from svrf_parser import ast, parse
from tests.parser_checks import CrossParserChecks, check_matrix


DEFS = "LAYER M 1\nLAYER N 2\nVARIABLE CAP ENVIRONMENT\n"
PARAMS = " DVPARAMS N low -.25 high 1.25 sync > .5"
CHECK = DEFS + "OUT = DFM DV M < .125" + PARAMS
INTERACT = DEFS + "OUT = DFM DV INTERACT M N" + PARAMS


def count_error(src, field, code="semantic.dv.maximum"):
    start = src.index(field, src.index("MAXIMUM"))
    return src, [(code, "error", start, start + len(field))]


class VoltagePrecisionTests(CrossParserChecks):
    def test_positive_integer_counts(self):
        cases = []
        for op in (CHECK, INTERACT):
            for field in ("1.0000000000000001", "9007199254740992.5", "18446744073709551616.1",
                          "((99999999999999999e-17))", "+ // wrap\r\n 2.0000000000000001",
                          "+ /* gap */\n(3.0000000000000001)", "1 * - // wrap\n (.5)",
                          "0", "(-2)", "(2 - 2)", "(3 / 2)"):
                src = op + " MAXIMUM " + field + "\nLAYER KEEP 3\nCOPY KEEP"
                cases.append(count_error(src, field))
            for field in ("1e400", "- // wrap\n 1e-500", "(1e308 * 10)", "EXP(1000)"):
                cases.append(count_error(op + " MAXIMUM " + field, field, "semantic.directive.invalid_value"))
            for field in ("ALL", "1", "+ // wrap\n (250e-1)", "1.25e2", "18446744073709551617",
                          "1e200", "(1.5 * 2)", "CEIL(.5)", "CAP", "(CAP + 1)", '"CAP"'):
                cases.append((op + " MAXIMUM " + field + "\nDRC MAXIMUM RESULTS ALL", []))
        cases.append((CHECK + " OPPOSITE EXTENDED .5 ABUT < 2.5 MAXIMUM ALL", []))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_only_reachable_counts(self):
        field = "+ /* count */ (1.0000000000000001)"
        src = (CHECK + "\n#IFDEF F\n#IFNDEF F\nMAXIMUM 1e500\n#ELSE\nMAXIMUM " + field
               + "\n#ENDIF\n#ELSE\nMAXIMUM ALL\n#ENDIF")
        check_matrix(self, [
            count_error(src, field),
            count_error(INTERACT + " MAXIMUM (1 / 0)", "(1 / 0)", "semantic.numeric.domain"),
            count_error(CHECK + " MAXIMUM missingCap", "missingCap", "semantic.reference.scalar_undefined"),
        ], strict=True)

    def test_incomplete_count_preserves_following_statement(self):
        strict_cases, recovery_cases = [], []
        for field, site, tail in (("+", "+", "LAYER KEEP 3"), ("-", "-", "KEEP = COPY M"),
                                  ("+", "+", "DRC MAXIMUM RESULTS ALL"), ("2 +", "2", "LAYER KEEP 3"),
                                  ("2\n+", "2", "KEEP = COPY M"), ("+ (1 + )", ")", "LAYER KEEP 3")):
            row = CHECK + " MAXIMUM " + field
            end = len(row)
            at = row.rindex(site)
            for gap in (" ", " // wrap\r\n"):
                src = row + gap + tail
                strict_cases.append((src, [("validation.parse_error", "error", at, at+len(site))]))
                recovery_cases.append((src, [
                    ("parser.parse_error", "warning", at, at+len(site)),
                    ("semantic.error_node", "error", len(DEFS), end),
                ]))
                error, kept = parse(src).statements[-2:]
                self.assertIsInstance(error, ast.ErrorNode)
                self.assertEqual((error.source_text, kept.source_text), (row[len(DEFS):], tail))
        check_matrix(self, strict_cases, strict=True)
        bad = CHECK + " MAXIMUM -"
        src = bad + "\nDFM DV INTERACT M N" + PARAMS + " MAXIMUM 0"
        recovery_cases.append((src, [
            ("parser.parse_error", "warning", len(bad)-1, len(bad)),
            ("semantic.dv.maximum", "error", len(src)-1, len(src)),
            ("semantic.error_node", "error", len(DEFS), len(bad)),
        ]))
        check_matrix(self, recovery_cases)
