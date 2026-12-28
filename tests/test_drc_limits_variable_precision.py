"""DRC counts retain fractional spelling through variable references."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_drc_limits import INVALID, LIMITS, PRINT


ROUNDED = "VARIABLE Quota 1.00000000000000001"


def invalid_count(definitions, head, field, tail=""):
    prefix = f"{definitions}\n{head} "
    return prefix + field + tail, [(INVALID, "error", len(prefix), len(prefix) + len(field))]


class DrcLimitsVariablePrecision(CrossParserChecks):
    def test_variable_counts(self):
        alias = ROUNDED + "\nVARIABLE FirstQuota Quota"
        nested = alias + "\nVARIABLE NextQuota FirstQuota"
        cases = []
        for head in (*LIMITS, PRINT):
            cases.extend([
                invalid_count(ROUNDED, head, "Quota"),
                invalid_count(alias, head, "FirstQuota"),
                invalid_count(nested, head, "+NextQuota"),
                invalid_count("VARIABLE Quota -1.00000000000000001", head, "-Quota"),
                invalid_count("VARIABLE Quota 1.25", head, "Quota"),
                (f"VARIABLE Quota 1.0\n{head} Quota", []),
                (f"VARIABLE Quota ENVIRONMENT\n{head} Quota", []),
                (f"{ROUNDED}\n{head} Quota + 0", []),
            ])
        check_matrix(self, cases, strict=True)

    def test_guarded_counts(self):
        definitions = f"#IFDEF Mode\n{ROUNDED}\n#ELSE\nVARIABLE Quota 1\n#ENDIF"
        check_matrix(self, [
            (f"{definitions}\n{PRINT} Quota", []),
            invalid_count(definitions + "\n#IFDEF Mode", PRINT, "Quota", "\n#ENDIF"),
        ], strict=True)
