"""Only histogram bin counts require integer operands."""

from tests.parser_checks import CrossParserChecks, check_matrix


class DfmHistogramIntegerFieldsTests(CrossParserChecks):
    def test_bin_count(self):
        head = "LAYER W 1\nDFM HISTOGRAM report W PROPERTY score "
        fraction = "7.00000000000000001"
        rounded = f"VARIABLE N {fraction}\n"
        guarded = "#IFDEF Flag\n" + rounded + "#ELSE\n"
        invalid = "semantic.histogram.bin_count"
        cases = []
        for defs, key, field, code in (
            ("", "BINS", fraction, invalid),
            ("", "BIN", "-" + fraction, invalid),
            ("", "BINS", "7.0", None),
            ("", "BINS", "7.5", invalid),
            (rounded, "BINS", "N", invalid),
            (rounded + "VARIABLE Alias -N\n", "BINS", "-Alias", invalid),
            ("VARIABLE N 7\n", "BINS", "N", None),
            ("VARIABLE N 7.5\n", "BINS", "N", invalid),
            (guarded + rounded + "#ENDIF\n", "BINS", "N", invalid),
            (guarded + "VARIABLE N 7\n#ENDIF\n", "BINS", "N", None),
            (rounded, "BINS", "(N + 0)", None),
            ("", "BINS", "(7 / 2)", invalid),
            ("", "BINS", "Missing", "semantic.reference.scalar_undefined"),
            ("", "STEP", fraction, None),
            (rounded, "AVERAGE", "N", None),
        ):
            prefix = defs + head + key + " "
            want = [(code, "error", len(prefix), len(prefix) + len(field))] if code else []
            cases.append((prefix + field, want))
        check_matrix(self, cases, strict=True)
