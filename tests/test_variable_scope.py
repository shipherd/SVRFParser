"""VARIABLE is deck-wide except inside a DMACRO definition."""

from svrf_parser import ast
from tests.parser_checks import CrossParserChecks, check_matrix


ASSERT = "DMACRO CheckQ N { DFM ASSERT NUMBER [POSITIVE] N }\n"
DUPLICATE = "semantic.duplicate_variable"
NUMBER = "semantic.dfm_assert.number"


def issue(src, code, site, severity="error"):
    start = src.rindex(site)
    return src, [(code, severity, start, start + len(site))]


class VariableScope(CrossParserChecks):
    def test_rule_uses_the_variable_statement_parser(self):
        src = ("FirstQ {\nVARIABLE BaseQ 2\nVARIABLE ValueQ (BaseQ + 1)\n"
               "VARIABLE ExternalQ ENVIRONMENT\nCOPY 1\n}\n"
               "SecondQ {\nVARIABLE = COPY 1\nCOPY VARIABLE\n}")
        program, _ = self.trees(src)
        first, second = program.statements
        self.assertTrue(all(isinstance(n, ast.VariableDef) for n in first.body[:3]))
        self.assertTrue(first.body[2].environment)
        self.assertIsInstance(second.body[0], ast.LayerAssignment)

    def test_rule_variables_are_visible_in_source_order(self):
        prefix = ASSERT + "FirstQ {\nVARIABLE RateQ -1\nCOPY 1\n}\n"
        check_matrix(self, [
            issue(prefix + "CMACRO CheckQ RateQ", NUMBER, "RateQ"),
            issue(prefix + "SecondQ { CMACRO CheckQ (RateQ + 1) }", NUMBER, "(RateQ + 1)"),
            issue(prefix + "VARIABLE AliasQ RateQ\nDFM ASSERT NUMBER [POSITIVE] AliasQ", NUMBER, "AliasQ"),
            (prefix.replace("-1", "ENVIRONMENT") + "CMACRO CheckQ RateQ", []),
            (prefix.replace("-1", "1").replace("FirstQ {", "LAYER RateQ 4\nFirstQ {")
             + "CMACRO CheckQ RateQ", []),
            issue(ASSERT + "CMACRO CheckQ rateQ\nFirstQ {\nVARIABLE RateQ 1\nCOPY 1\n}",
                  "semantic.variable.before_definition", "rateQ"),
        ], strict=True)

    def test_duplicate_site_is_the_later_declaration_not_the_actual(self):
        first = "FirstQ {\nVARIABLE RateQ 3\nCOPY 1\n}\n"
        second = "SecondQ {\nVARIABLE rateQ -1\nCMACRO CheckQ rateQ\n}"
        cases = [issue(ASSERT + before + after, DUPLICATE, "VARIABLE rateQ -1")
                 for before, after in (("VARIABLE RateQ 3\n", second), (first, second),
                                       (first, "VARIABLE rateQ -1"))]
        cases.append(issue("FirstQ { VARIABLE RateQ 3 VARIABLE rateQ -1\nCOPY 1\n}",
                           DUPLICATE, "VARIABLE rateQ -1"))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_duplicate_configuration_coverage(self):
        decl = "VARIABLE RateQ 2\n"
        again = "VARIABLE rateQ 3"
        guard = "#IFDEF FlagQ\n"
        one = guard + decl + "#ENDIF\n"
        both = guard + decl + "#ELSE\nVARIABLE RateQ 4\n#ENDIF\n"
        cases = [
            (both, []),
            (one + "#IFNDEF FlagQ\n" + again + "\n#ENDIF", []),
            (decl + guard + again + "\n#ENDIF", []),
            (one + again, []),
            (one + "#IFDEF OtherQ\n" + again + "\n#ENDIF", []),
            ("#UNDEFINE FlagQ\n" + decl + guard + again + "\n#ENDIF", []),
            issue(guard + decl + again + "\n#ENDIF", DUPLICATE, again),
            issue(one + guard + again + "\n#ENDIF", DUPLICATE, again),
            issue(both + again, DUPLICATE, again),
            issue("#DEFINE FlagQ\n" + decl + guard + again + "\n#ENDIF", DUPLICATE, again),
        ]
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)

    def test_rule_body_preserves_inner_guards(self):
        prefix = ASSERT + "FirstQ {\n#IFDEF FlagQ\nVARIABLE RateQ -1\n#ENDIF\nCOPY 1\n}\n"
        call = "CMACRO CheckQ RateQ"
        for strict in (False, True):
            check_matrix(self, [
                issue(prefix + call, "semantic.reference.conditional", "RateQ", "error" if strict else "warning"),
                issue(prefix + "#IFDEF FlagQ\n" + call + "\n#ENDIF", NUMBER, "RateQ"),
                (prefix + "#IFNDEF FlagQ\nVARIABLE RateQ 1\n#ENDIF\n" + call, []),
                issue(prefix + "#IFDEF FlagQ\nVARIABLE RateQ 1\n#ENDIF", DUPLICATE, "VARIABLE RateQ 1"),
            ], strict=strict)

    def test_macro_shadowing_is_private(self):
        src = ("VARIABLE RateQ 3\n"
               "DMACRO OneQ {\nVARIABLE RateQ -1\nDFM ASSERT NUMBER [POSITIVE] rateQ\n}\n"
               "DMACRO TwoQ {\nVARIABLE RateQ 1\nDFM ASSERT NUMBER [POSITIVE] RateQ\n}\n"
               "DFM ASSERT NUMBER [POSITIVE] RateQ")
        check_matrix(self, [issue(src, NUMBER, "rateQ")], strict=True)
        self.trees('DMACRO AliasQ { VARIABLE TagQ "VARIABLE" "other" VARIABLE CountQ 1 }')
