"""Integer-only DFM geometry and size fields retain VARIABLE precision."""

from tests.parser_checks import CrossParserChecks, check_matrix


LAYERS = "LAYER Sheet 1\nRims = DFM OR EDGE Sheet\n"
ROUNDED = "VARIABLE Quota 2.00000000000000001\n"
FIELDS = (
    ("CIRCLE GENERATE Sheet ", "semantic.dfm_circle.vertices"),
    ("STRIPE Sheet .25 .5 VERTICAL DISTRIBUTE ", "semantic.dfm_geometry.distribute"),
    ("SEGMENT (Rims) .25 .5 DISTRIBUTE ", "semantic.dfm_geometry.distribute"),
    ("SIZE Sheet BY P BEVEL ", "semantic.dfm_size.bevel"),
)


class DfmGeometryVariablePrecision(CrossParserChecks):
    def test_variable_precision(self):
        prefix = LAYERS + ROUNDED + "VARIABLE Mirror Quota\nVARIABLE Whole 2\nOut = DFM "
        cases = []
        for head, code in FIELDS:
            start = prefix + head
            for field in ("Quota", "Mirror", "-(-Quota)"):
                src = start + field
                cases.append((src, [(code, "error", len(start), len(src))]))
            for field in ("Whole", "(Quota + 1)"):
                cases.append((start + field, []))

        cases.extend([
            (prefix + "SEGMENT Rims Quota", []),
            (prefix + "SIZE Sheet BY P STEP Quota TRUNCATE Quota", []),
            (LAYERS + "VARIABLE Quota ENVIRONMENT\nOut = DFM SIZE Sheet BY P BEVEL Quota", []),
            (LAYERS + "#IFDEF Flag\n" + ROUNDED + "#ELSE\nVARIABLE Quota 2\n#ENDIF\n"
             "Out = DFM CIRCLE GENERATE Sheet Quota", []),
        ])
        check_matrix(self, cases, strict=True)
