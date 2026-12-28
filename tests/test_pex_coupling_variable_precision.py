"""Integer precision through variable references in PEX and PERC."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_perc_voltage_limit import INVALID, LIMIT, YES
from tests.test_pex_coupling import REFERENCE


ROUNDED = "VARIABLE Quota 1.00000000000000001\n"


class PexCouplingVariablePrecisionTests(CrossParserChecks):
    def test_integer_operands(self):
        cases = []
        for key, definitions, field in (
            ("GRID_SIZE", ROUNDED, "Quota"),
            ("ITERATION_LIMIT", ROUNDED + "VARIABLE Steps Quota\n", "Steps"),
            ("REGRID_LIMIT", ROUNDED, "-(-Quota)"),
            ("GRID_SIZE", "VARIABLE Quota 1.25\n", "Quota"),
        ):
            for command in (f"{REFERENCE} {key}", f"{YES}\n{LIMIT}"):
                prefix = f"{definitions}{command} "
                src = prefix + field
                cases.append((src, [(INVALID, "error", len(prefix), len(src))]))

        for definitions in (
            "VARIABLE Quota 1.0\n",
            "VARIABLE Quota ENVIRONMENT\n",
            f"#IFDEF mode\n{ROUNDED}#ELSE\nVARIABLE Quota 1\n#ENDIF\n",
        ):
            cases.append((f"{definitions}{REFERENCE} GRID_SIZE Quota\n{YES}\n{LIMIT} Quota", []))
        cases.append((f"{ROUNDED}{REFERENCE} GRID_SIZE Quota + 1\n{YES}\n{LIMIT} Quota + 1", []))
        cases.append((f"{ROUNDED}{REFERENCE} ITERATION_TOLERANCE Quota "
                      "REGRID_ABORT_FACTOR Quota REGRID_MULTIPLIER Quota", []))
        check_matrix(self, cases, strict=True)
