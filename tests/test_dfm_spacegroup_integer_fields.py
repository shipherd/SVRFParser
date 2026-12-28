"""Only the BEVEL count requires an exact integer in a fill space group."""

from tests.parser_checks import CrossParserChecks, check_matrix


class DfmSpacegroupIntegerFieldsTests(CrossParserChecks):
    def test_bevel(self):
        head = 'LAYER Rail 1\nDFM SPEC FILL SPACEGROUP "G" SPACE BEVEL '
        fraction = "7.00000000000000001"
        rounded = f"VARIABLE Steps {fraction}\n"
        guarded = "#IFDEF Flag\n" + rounded + "#ELSE\n"
        bevel = "semantic.dfm_spacegroup.bevel"
        cases = []
        for defs, field, code in (
            ("", fraction, bevel),
            ("", "7.0", None),
            ("", "0", bevel),
            ("", "7.5", bevel),
            (rounded, "Steps", bevel),
            (rounded + "VARIABLE Alias Steps\n", "+Alias", bevel),
            ("VARIABLE Steps 7\n", "Steps", None),
            (guarded + rounded + "#ENDIF\n", "Steps", bevel),
            (guarded + "VARIABLE Steps 7\n#ENDIF\n", "Steps", None),
            (rounded, "(Steps + 0)", None),
            ("", "(7 / 2)", bevel),
            ("", "Missing", "semantic.reference.scalar_undefined"),
        ):
            prefix = defs + head
            want = [(code, "error", len(prefix), len(prefix) + len(field))] if code else []
            cases.append((prefix + field + " .5 Rail", want))
        cases.extend([(head + f"2 {fraction} Rail", []), (rounded + head + "2 Steps Rail", [])])
        check_matrix(self, cases, strict=True)
