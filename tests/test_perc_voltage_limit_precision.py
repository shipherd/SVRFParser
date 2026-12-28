"""Exact distance counts, finite scalar inputs and recovery at the next statement."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_perc_voltage_limit import INVALID, LIMIT, YES


def error(src, field, code=INVALID):
    start = src.rindex(field)
    return code, "error", start, start + len(field)


class PercVoltageLimitPrecisionTests(CrossParserChecks):
    def test_literal_precision_and_finite_range(self):
        cases = [(f"{LIMIT} {field} {YES}", []) for field in (
            "-0", "0e-500", "9007199254740993", "90071992547409930e-1", "1e300",
            "+ // sign\r\n 1.2000E+1", "- // sign\r\n (-20.00e-1)", "-(- /* 3.5 */ 20.00e-1)",
        )]
        for field in ("0.99999999999999999", "9007199254740992.5", "90071992547409931e-1",
                      "((1.00000000000000001))", "+ // sign\r\n 1.00000000000000001",
                      "+ // sign\r\n (1.00000000000000001)", "- // sign\n -1.00000000000000001",
                      "-(- /* 2 */ 1.00000000000000001)", "(+ // sign\n 1.20000000000000001E+1)",
                      "- // sign\n 2", "+1e500", "- // sign\r\n 1e-500", "9" * 400,
                      "1e308 * 10", "1e-250 / 1e250", "MAX(1, 1e500)"):
            src = f"{LIMIT} {field} {YES}"
            cases.append((src, [error(src, field)]))
        check_matrix(self, cases, strict=True)

    def test_scalar_inputs(self):
        cases = []
        for value in ("+ // sign\r\n 1e-500", "-(-1e500)", "1e200 * 1e200", "EXP(1000)",
                      "1e-250 / 1e250"):
            src = f"VARIABLE steps {value}\n{LIMIT} CEIL(steps)\n{YES}"
            cases.append((src, [error(src, "steps")]))
        for value in ("ENVIRONMENT", "1.25", "1.25 * 2"):
            cases.append((f"VARIABLE steps {value}\n{LIMIT} CEIL(steps)\n{YES}", []))
        for field, code in (("3 / 2", INVALID), ("3 / 0", "semantic.numeric.domain"),
                            ("missingSteps", "semantic.reference.scalar_undefined")):
            src = f"{YES}\n{LIMIT} {field}"
            cases.append((src, [error(src, field, code)]))
        src = f"VARIABLE steps SQRT(-1)\n{LIMIT} steps\n{YES}"
        cases.append((src, [error(src, "SQRT(-1)", "semantic.numeric.domain")]))
        cases.append((f"VARIABLE sourceN ENVIRONMENT\nVARIABLE steps (sourceN + 1)\n{LIMIT} steps\n{YES}", []))
        cases.append((f"{YES}\n{LIMIT} (1.5 * 2)\n{LIMIT} FLOOR(1.00000000000000001)", []))
        check_matrix(self, cases, strict=True)

    def test_reachable_limits_and_bindings(self):
        field = "2.00000000000000001"
        src = f"{YES}\n#DEFINE mode\n#IFNDEF mode\n{LIMIT} 1e500\n#ELSE\n{LIMIT} {field}\n#ENDIF"
        cases = [(src, [error(src, field)])]
        for other in ("2", "ENVIRONMENT", "+1e500"):
            src = (f"#IFDEF mode\nVARIABLE steps EXP(1000)\n#ELSE\nVARIABLE steps {other}\n#ENDIF\n"
                   f"{LIMIT} steps\n{YES}")
            cases.append((src, [error(src, "steps")] if other == "+1e500" else []))
        check_matrix(self, cases, strict=True)

    def test_following_operations(self):
        cases = []
        field = "+ // sign\r\n 2.00000000000000001"
        for tail in ("AND 3 5", "7 ANGLE > 2.5", "(4 OR 6) SIZE BY 1.5", "7 WITH LENGTH > 2.5",
                     "7 NET pin", "NET AREA RATIO 1 2 > 3"):
            src = f"{YES}\n{LIMIT} {field} {tail}"
            cases.append((src, [error(src, field)]))
        check_matrix(self, cases, strict=True)

    def test_recovery_keeps_next_limit(self):
        cases = []
        field = "1.00000000000000001"
        for bad, site, tail in (("+", "+", ""), ("-", "-", ""), ("+ // sign\r\n (3 + )", ")", ""),
                                ("+", "+", "7 ANGLE > 2.5\n"), ("3 +", "3", "(4 OR 6) SIZE BY 1.5\n"),
                                ("3 4", "4", "7 ANGLE > 2.5\n"), ("3 4", "4", "7 NET pin\n"),
                                ("3 4", "4", "7 WITH LENGTH > 2.5\n"), ("3 4", "4", "NET AREA RATIO 1 2 > 3\n")):
            row = f"{LIMIT} {bad}"
            for gap in (" ", " // next\r\n"):
                src = f"{row}{gap}{tail}{LIMIT} {field}\n{YES}"
                start = row.rindex(site)
                cases.append((src, [
                    ("parser.parse_error", "warning", start, start + len(site)),
                    error(src, field),
                    error(src, row, "semantic.error_node"),
                ]))
        check_matrix(self, cases)
