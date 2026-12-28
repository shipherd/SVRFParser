"""Variable precision in OFFGRID fields and redundant via count bounds."""

from tests.parser_checks import CrossParserChecks, check_matrix
from tests.test_via_redundancy import COUNT, SPEC


class VariablePrecisionTests(CrossParserChecks):
    def test_integer_operands(self):
        cases = []
        rounded = "VARIABLE Quota 1.00000000000000001\n"
        alias = rounded + "VARIABLE Amount Quota\n"
        grid = "LAYER W 1\nX = OFFGRID W "
        count = "X = " + COUNT + " Mix "

        def add(src, code=None, site=""):
            pos = src.rindex(site) if code else 0
            cases.append((src, [(code, "error", pos, pos + len(site))] if code else []))

        add(rounded + grid + "Quota", "semantic.offgrid.resolution", "Quota")
        add(alias + grid + "2 Amount", "semantic.offgrid.resolution", "Amount")
        add(rounded + grid + "2 OFFSET (-Quota) 0", "semantic.offgrid.offset", "(-Quota)")
        add(rounded + "LAYER W 1\nLAYER B 2\nX = OFFGRID (W INSIDE EDGE B) 2 OFFSET INSIDE BY Quota",
            "semantic.offgrid.offset", "Quota")
        add(rounded + grid + "(Quota + 0) REGION Quota")
        add("VARIABLE Quota 2\n" + grid + "Quota OFFSET 0 Quota REGION 1.5")
        add("VARIABLE Quota 0.29 * 100\n" + grid + "Quota")

        add(SPEC + rounded + count + ">= Quota < 1", "semantic.via.count", "Quota")
        add(SPEC + alias + count + "== (+Amount)", "semantic.via.count", "(+Amount)")
        add(SPEC + rounded + count + '== "Quota"', "semantic.via.count", '"Quota"')
        add(SPEC + rounded + count + '== (+"Quota")', "semantic.via.count", '(+"Quota")')
        add(SPEC + rounded + count + "== (Quota + 0)")
        add(SPEC + "VARIABLE Quota 0.29 * 100\n" + count + "== Quota", "semantic.via.count", "Quota")

        for before in ("VARIABLE Quota 1\n", "VARIABLE Quota ENVIRONMENT\n",
                       "#IFDEF F\n" + rounded + "#ELSE\nVARIABLE Quota 1\n#ENDIF\n"):
            add(before + grid + "Quota")
            add(SPEC + before + count + "== Quota")
        check_matrix(self, cases, strict=True)
