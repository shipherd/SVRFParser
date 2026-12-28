"""Signed scale factors for density and net area ratio reports."""

from tests.parser_checks import CrossParserChecks, check_matrix


class ScaleChangesReferenceCases(CrossParserChecks):
    def test_signed_scale_factors(self):
        cases = []
        for head in ("DRC MAGNIFY NAR ", "DRC MAGNIFY DENSITY "):
            for expr in ("+(.25)", "-(-(2))", "+(1e300)"):
                cases.append((head + expr, []))
            for expr in ("-(1e500)", "+(1e500)", "-(+(1e500))", "-1e500", "-(2)", "+(0)"):
                end = len(head) + len(expr)
                cases.append((head + expr + " // tail", [
                    ("semantic.directive.invalid_value", "error", len(head), end),
                ]))
            cases.append((head + "-(1 / 0)", [
                ("semantic.numeric.domain", "error", len(head) + 1, len(head) + len("-(1 / 0)")),
            ]))
        for strict in (False, True):
            check_matrix(self, cases, strict=strict)
