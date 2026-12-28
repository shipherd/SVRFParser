"""Numeric variable operands of the results database precision setting."""

from tests.parser_checks import CrossParserChecks


HEAD = "DRC RESULTS DATABASE PRECISION"


class DatabaseUnitEdges(CrossParserChecks):
    def test_declared_names(self):
        prefix = 'VARIABLE grid.den 3\nVARIABLE "grid-num" 8\n'
        for args in ('GRID.den', '"grid-num"', 'grid.den "GRID-NUM"'):
            with self.subTest(args=args):
                src = prefix + HEAD + " " + args
                self.trees(src)
                self.check(src)

    def test_system_variables(self):
        for args in ("$pRecision", "$PRECISION_D $precision_N"):
            with self.subTest(args=args):
                setting = HEAD + " " + args
                self.trees(setting)
                self.check(setting)
                repeated = HEAD + " 7"
                self.check(setting + "\n" + repeated, "semantic.results.duplicate", repeated)

    def test_invalid_operands_do_not_reserve_setting(self):
        prefix = 'VARIABLE grid.den 0\nVARIABLE "grid-num" 1.5\n'
        for args in ('grid.den', '3 "grid-num"', '"12"', '$PRECISION_X', '$PRECISION_D 0'):
            with self.subTest(args=args):
                setting = HEAD + " " + args
                self.check(prefix + setting + "\n" + HEAD + " 7", "semantic.directive.invalid_value", setting)
