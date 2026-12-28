"""Reference resolution for counts in polygon selections and report options."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_dfm_voltage_precision import CHECK, INTERACT


LAYERS = "LAYER M 1\nLAYER N 2\n"
HEADS = (
    (LAYERS + "X = AND M > ", "semantic.boolean.count"),
    (LAYERS + "X = NET AREA RATIO M N > 1 RDB o M MAXIMUM ", "semantic.ratio.maximum"),
    (CHECK + " MAXIMUM ", "semantic.dv.maximum"),
    (INTERACT + " MAXIMUM ", "semantic.dv.maximum"),
)
ROUNDED = "1.00000000000000001"


class OperationCounts(CrossParserChecks):
    def test_known_and_unknown_counts(self):
        cases = []
        for head, code in HEADS:
            for number, field, invalid in (
                (ROUNDED, "Quota", True), (ROUNDED, "+Quota", True), ("-" + ROUNDED, "-Quota", True),
                ("1.5", "Quota", True), ("1.5", "(Quota * 2)", False), ("1.25e2", "Quota", False),
                ("0", "Quota", code == "semantic.dv.maximum"), ("ENVIRONMENT", "Quota", False),
                (ROUNDED, "(Quota + 1)", False),
            ):
                prefix = "VARIABLE BaseCount " + number + "\nVARIABLE Quota BaseCount\n" + head
                src = prefix + field
                cases.append((src, [(code, "error", len(prefix), len(src))] if invalid else []))
            if code != "semantic.ratio.maximum":
                prefix = "VARIABLE Quota " + ROUNDED + "\n" + head
                src = prefix + '"Quota"'
                cases.append((src, [(code, "error", len(prefix), len(src))]))
        check_matrix(self, cases, strict=True)

    def test_voltage_option_uses_its_own_guard(self):
        definitions = f"#IFDEF Mode\nVARIABLE Quota {ROUNDED}\n#ELSE\nVARIABLE Quota 1\n#ENDIF\n"
        src = definitions + CHECK + "\n#IFDEF Mode\nMAXIMUM Quota\n#ELSE\nMAXIMUM Quota\n#ENDIF"
        start = src.index("Quota", src.index("MAXIMUM"))
        check_matrix(self, [
            (src, [("semantic.dv.maximum", "error", start, start + len("Quota"))]),
            (definitions + CHECK + " MAXIMUM Quota", []),
        ], strict=True)
