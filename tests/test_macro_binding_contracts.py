"""Call-site binding and diagnostic ownership for direct assertion macros."""

from tests.parser_checks import CrossParserChecks, check_matrix


DOMAIN = "semantic.numeric.domain"
RANGE = "semantic.directive.invalid_value"
NUMBER = "semantic.dfm_assert.number"
LAYER = "semantic.dfm_assert.layer"
VARIABLE = "semantic.macro.numeric_variable"
UNDEFINED = "semantic.reference.scalar_undefined"


def case(src, *errors):
    return src, sorted((code, "error", src.rindex(site), src.rindex(site) + len(site))
                       for code, site in errors)


def pair(expr, actuals, caller=""):
    return ("DMACRO MixQ A B { DFM ASSERT NUMBER [POSITIVE] " + expr + " }\n"
            + caller + "CMACRO MixQ " + actuals)


class MacroBindingContracts(CrossParserChecks):
    def test_failure_does_not_change_the_remaining_argument_contracts(self):
        expr = "(1 / A + B)"
        caller = "VARIABLE OffsetQ 4\n"
        cases = [
            case(pair(expr, "0 (OffsetQ + 1)", caller), (DOMAIN, "0")),
            case(pair(expr, "0 (MissingQ + 1)"), (DOMAIN, "0"), (UNDEFINED, "MissingQ")),
            case(pair(expr, '0 "wrong"'), (DOMAIN, "0"), (NUMBER, '"wrong"')),
            case(pair(expr, "0 (SQRT(-1))"), (DOMAIN, "0"), (DOMAIN, "SQRT(-1)")),
            case(pair("(A * 10 + B)", "1e308 (OffsetQ + 1)", caller), (RANGE, "1e308")),
            case(pair("(1 / 0 + B)", "2 (OffsetQ + 1)", caller), (DOMAIN, "1 / 0")),
        ]
        check_matrix(self, cases, strict=True)

    def test_failure_sites_belong_to_the_failing_operation(self):
        caller = "VARIABLE BigQ 1e308\n"
        deep = "(" + "ABS(" * 20 + "(1e308 * 10 + A)" + ")" * 20 + " + B)"
        cases = [
            case(pair("(A + B * 10)", "4 1e308"), (RANGE, "1e308")),
            case(pair("MAX(A, EXP(B))", "4 999"), (RANGE, "999")),
            case(pair("(A + B / 1e-10)", "4 BigQ", caller), (RANGE, "BigQ")),
            case(pair("(A + B)", "1e308 1e308"), (RANGE, "CMACRO MixQ 1e308 1e308")),
            case(pair("(A + B)", "3 (BigQ * 10)", caller), (RANGE, "BigQ * 10")),
            case(pair("(A + (1e308 * 10))", "1 2"), (RANGE, "(A + (1e308 * 10))")),
            case(pair(deep, "1 2"), (RANGE, deep)),
            case(pair("(A / (B - B))", "8 (4 + 2)"), (DOMAIN, "(4 + 2)")),
            case(pair("(A % (B - 3))", "8 3"), (DOMAIN, "3")),
            case(pair("SQRT(A - B)", "2 9"), (DOMAIN, "CMACRO MixQ 2 9")),
            case(pair("(A + LOG(B))", "4 -2"), (DOMAIN, "-2")),
        ]
        check_matrix(self, cases, strict=True)

    def test_repeated_references_in_a_wide_signature(self):
        params = " ".join(f"Param{i}" for i in range(10))
        prefix = ("DMACRO WideQ " + params + " {\n"
                  "DFM ASSERT NUMBER [INTEGER] (-Param9)\n"
                  "DFM ASSERT NUMBER [POSITIVE] (Param9 + Param0)\n"
                  "DFM ASSERT LAYERS [ORIGINAL] Param8\n}\n"
                  "LAYER TrackQ 4\nVARIABLE RateQ 1.00000000000000001\n"
                  "CMACRO WideQ 2 3 4 5 6 7 8 9 TrackQ ")
        check_matrix(self, [
            case(prefix + "(RateQ)", (NUMBER, "(RateQ)")),
            case(prefix + "(MissingQ + 1)", (UNDEFINED, "MissingQ")),
            case(prefix + "(1 / 0)", (DOMAIN, "1 / 0")),
            case(prefix + "(4 + 1)"),
        ], strict=True)

    def test_only_definite_layer_values_are_not_numbers(self):
        caller = "LAYER Rail 1\nEdgeQ = LENGTH Rail > 1\n"
        alternatives = "#IFDEF FlagQ\nVARIABLE ValueQ 2\n#ELSE\nVARIABLE ValueQ 3\n#ENDIF\n"
        cases = [
            case(pair("(A + B)", "Rail 2", caller), (NUMBER, "Rail")),
            case(pair("(B + B)", "1 EdgeQ", caller), (NUMBER, "EdgeQ")),
            case(pair("(A + B)", "1 (Rail + 4)", caller), (NUMBER, "Rail")),
            case(pair("(A + B)", "1 (MissingQ + 4)", caller), (UNDEFINED, "MissingQ")),
            case(pair("(A + B)", "1 ValueQ", caller + "VARIABLE ValueQ ENVIRONMENT\n")),
            case(pair("(A + B)", "1 ValueQ", caller + "VARIABLE ValueQ 4\n")),
            case(pair("(A + B)", "1 Rail", caller + "VARIABLE Rail 4\n")),
            case(pair("(A + B)", "1 ValueQ", caller + alternatives)),
            case(pair("(A + 1)", "2 Rail", caller)),
        ]
        check_matrix(self, cases, strict=True)

    def test_mixed_positions_and_caller_shadowing(self):
        prefix = ("DMACRO MixedQ FirstQ PinQ OtherQ {\n"
                  "DFM ASSERT LAYERS [ORIGINAL] pinQ\n"
                  "DFM ASSERT NUMBER [NONZERO] (otherQ - FirstQ - DeltaQ)\n}\n"
                  "LAYER MetalQ 8\nVARIABLE DeltaQ 2\nVARIABLE FirstQ 4\n"
                  "CMACRO MixedQ ")
        call = "CMACRO MixedQ 3 MetalQ (FirstQ + 1)"
        check_matrix(self, [
            case(prefix + "3 MetalQ (FirstQ + 1)", (NUMBER, call)),
            case(prefix + "3 MetalQ (FirstQ + 2)"),
            case(prefix + '3 "MetalQ" (FirstQ + 2)'),
            case(prefix + '3 -7 "other"', (LAYER, "-7"), (NUMBER, '"other"')),
            case(prefix + "3 (2 + 3) 7", (LAYER, "(2 + 3)")),
        ], strict=True)

    def test_other_macro_arguments_still_require_constants(self):
        caller = "VARIABLE AmountQ 3\n"
        unused = pair("(A + 1)", "4 (AmountQ + 1)", caller)
        nested = ("DMACRO InnerQ A { DFM ASSERT NUMBER [POSITIVE] A }\n"
                  "DMACRO RelayQ A { CMACRO InnerQ A }\n" + caller + "CMACRO RelayQ (AmountQ + 1)")
        ordinary = ("DMACRO SinkQ X { COPY 1 }\n"
                    "DMACRO RelayQ A B { CMACRO SinkQ (A / (B - B)) }\n"
                    "CMACRO RelayQ 4 (1 + 3)")
        check_matrix(self, [
            case(unused, (VARIABLE, "AmountQ")),
            case(nested, (VARIABLE, "AmountQ")),
            case(ordinary, (DOMAIN, "(1 + 3)")),
        ], strict=True)
