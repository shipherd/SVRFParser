"""Exact variable counts for PEX inductance and netlist limits."""

from tests.parser_checks import CrossParserChecks, check_matrix


class PexInductanceLimitsVariablePrecisionTests(CrossParserChecks):
    def test_variable_counts(self):
        cases = []
        for command, count in (("PEX INDUCTANCE MAX RETURNS", "1"), ("PEX NETLIST LINEWRAP", "80")):
            rounded = count + ".00000000000000001"
            definition = f"VARIABLE Quota {rounded}\n"
            use = command + " Quota"
            for declarations, field in (
                (definition, "Quota"),
                (definition + "VARIABLE OtherQuota Quota\n", "OtherQuota"),
                (f"VARIABLE Quota -{rounded}\n", "-Quota"),
                (f"VARIABLE Quota {count}.5\n", "Quota"),
            ):
                src = declarations + command + " " + field
                start = src.rindex(field)
                cases.append((src, [("semantic.directive.invalid_value", "error", start, start + len(field))]))
            cases.extend([
                (f"VARIABLE Quota {count}.0\n" + use, []),
                (definition + use + " + 0", []),
                ("VARIABLE Quota ENVIRONMENT\n" + use, []),
                (f"#IFDEF Mode\n{definition}#ELSE\nVARIABLE Quota {count}\n#ENDIF\n" + use, []),
            ])
        cases.append(("VARIABLE Quota 1.00000000000000001\n"
                      "PEX INDUCTANCE MINLENGTH Quota\nPEX INDUCTANCE RANGE Quota", []))
        check_matrix(self, cases, strict=True)
