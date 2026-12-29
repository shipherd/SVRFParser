"""Direct assertion macros bind numeric operands without expanding the body."""

from tests.parser_checks import CrossParserChecks, check_matrix


NUMBER = "semantic.dfm_assert.number"
LAYER = "semantic.dfm_assert.layer"


def failure(src, site, code=NUMBER):
    start = src.rindex(site)
    return src, [(code, "error", start, start + len(site))]


class DfmAssertMacroBindings(CrossParserChecks):
    def test_nested_operands_in_caller_scope(self):
        head = ("DMACRO CheckQ N { DFM ASSERT NUMBER [POSITIVE] (n - 4) }\n"
                "VARIABLE BaseQ 6\nCMACRO CheckQ ")
        cases = [(head + actual, []) for actual in ("5", "BaseQ", "(BaseQ + 1)", "BaseQ-1")]
        for actual in ("2", "-3", "(2 + 2)", "(BaseQ - 2)", "BaseQ-3"):
            cases.append(failure(head + actual, actual))
        cases.append(failure(head + "(MissingQ - 1)", "MissingQ", "semantic.reference.scalar_undefined"))
        cases.append(failure(head + "(2 / 0)", "2 / 0", "semantic.numeric.domain"))
        repeated = head.replace("n - 4", "n - n")
        cases.append(failure(repeated + "(MissingQ + 1)", "MissingQ", "semantic.reference.scalar_undefined"))
        cases.append(failure(repeated + "(1 / 0)", "1 / 0", "semantic.numeric.domain"))
        cases.append(failure(head + "TooLateQ\nVARIABLE toolateq 9", "TooLateQ",
                             "semantic.variable.before_definition"))
        mixed = "DMACRO CheckQ N { DFM ASSERT NUMBER [POSITIVE] (n - OffsetQ) }\n"
        cases.extend([
            failure(mixed + "VARIABLE OffsetQ 4\nCMACRO CheckQ 2", "2"),
            (mixed + "VARIABLE OffsetQ ENVIRONMENT\nCMACRO CheckQ 2", []),
            failure(mixed + "VARIABLE OffsetQ 4\nVARIABLE N 3\nCMACRO CheckQ (N + 1)", "(N + 1)"),
        ])
        check_matrix(self, cases, strict=True)

    def test_restrictions_and_failure_origins(self):
        cases = []
        for restriction, expr, actual, site, code in (
            ("POSITIVE", "MAX(N, N + 1)", "-3", "-3", NUMBER),
            ("NONZERO", "(N - N)", "3", "3", NUMBER),
            ("NONNEGATIVE", "(2 - ABS(-N))", "3", "3", NUMBER),
            ("INTEGER", "(-N)", "1.00000000000000001", "1.00000000000000001", NUMBER),
            ("INTEGER", "(+N)", "(RoundedQ)", "(RoundedQ)", NUMBER),
            ("INTEGER", "(N / 2)", "3", "3", NUMBER),
            ("GRID", "(N / 10)", "2", "2", NUMBER),
            ("POSITIVE", "SQRT(N - 4)", "2", "2", "semantic.numeric.domain"),
            ("POSITIVE", "(N * 10)", "1e308", "1e308", "semantic.directive.invalid_value"),
            ("POSITIVE", "(N / 0)", "2", "(N / 0)", "semantic.numeric.domain"),
            ("POSITIVE", "(N + 1e400)", "2", "(N + 1e400)", "semantic.directive.invalid_value"),
        ):
            src = ("DMACRO CheckQ N { DFM ASSERT NUMBER [" + restriction + "] " + expr + " }\n"
                   "VARIABLE RoundedQ 1.00000000000000001\nCMACRO CheckQ " + actual + "\nPRECISION 8")
            cases.append(failure(src, site, code))
        pair = "DMACRO PairQ A B { DFM ASSERT NUMBER [POSITIVE] (A - B) }\n"
        cases.extend([
            (pair + "CMACRO PairQ 4 1", []),
            failure(pair + "CMACRO PairQ 1 4", "CMACRO PairQ 1 4"),
            failure(pair.replace("A - B", "A / B") + "CMACRO PairQ 1 0", "0", "semantic.numeric.domain"),
            (pair.replace("POSITIVE", "GRID") + "CMACRO PairQ 1 .125\nPRECISION 8", []),
        ])
        check_matrix(self, cases, strict=True)

    def test_reject_known_wrong_types_at_actual(self):
        cases = []
        for field, actual, code in (
            ("NUMBER N", '"abc"', NUMBER),
            ("NUMBER [INTEGER] (N + N)", '"abc"', NUMBER),
            ("LAYERS N", "-1", LAYER),
            ("LAYERS [ORIGINAL] N", "+2", LAYER),
            ("LAYERS N", "(2 + 3)", LAYER),
        ):
            src = "DMACRO CheckQ SpareQ N { DFM ASSERT " + field + " }\nCMACRO CheckQ 3 " + actual
            cases.append(failure(src, actual, code))
        check_matrix(self, cases)
        check_matrix(self, cases, strict=True)

    def test_only_unambiguous_direct_calls(self):
        definition = "DMACRO CheckQ N { DFM ASSERT NUMBER [POSITIVE] (N - 4) }"
        call = "CMACRO CheckQ 2"
        duplicate = definition.replace("CheckQ N", "CheckQ N N")
        ordinary = definition.replace(" }", "\nCOPY Rail }")
        spare = definition.replace("CheckQ N", "CheckQ N SpareQ")
        check_matrix(self, [
            ("LAYER Rail 1\n" + ordinary + "\n" + call, []),
            ("#IFDEF FlagQ\n" + definition + "\n" + call + "\n#ENDIF", []),
            (definition + "\nDMACRO OuterQ N { CMACRO CheckQ N }\nCMACRO OuterQ 2", []),
            failure(definition + "\n" + call + " 3", call + " 3", "semantic.macro.argument_count"),
            failure(duplicate + "\n" + call + " 3", duplicate, "semantic.macro.duplicate_parameter"),
            failure(definition + "\n" + definition + "\n" + call, definition, "semantic.duplicate_macro"),
            failure(spare + "\nVARIABLE BaseQ 2\nCMACRO CheckQ 5 (BaseQ + 1)",
                    "BaseQ", "semantic.macro.numeric_variable"),
        ], strict=True)
