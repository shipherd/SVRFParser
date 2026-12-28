"""Distance fields, trace selectors and adjacent layer operations."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets
from tests.test_perc_voltage_limit import ALIAS, DUPLICATE, ENABLE, INVALID, LIMIT, MISSING, REQUIRED, YES


class PercVoltageLimitBoundaryTests(CrossParserChecks):
    def test_prefix_operations_keep_the_required_scalar(self):
        for value, tail in (("0", "AND 3 5"), ("(8 - 2)", "OR 4 6"), ("1.5", "AND 7 9")):
            with self.subTest(value=value):
                src = f"{YES}\n{LIMIT} {value} {tail}"
                tree, _ = self.trees(src)
                _, limit, operation = tree.statements
                self.assertEqual(limit.arguments[0].source_text, value)
                self.assertEqual(operation.source_text, tail)
                self.check(src, INVALID if value == "1.5" else None, value)

    def test_postfix_operations_own_their_left_input(self):
        for tail in ("3 LENGTH <= 4", "(2 OR 3) PERIMETER > 7", "8 WITH WIDTH < 2",
                     "4 ANGLE > 2", "(1 OR 2) SIZE BY 3", "5 COPY", '7 NET "a"'):
            for value in ("", " 0"):
                for gap in (" ", " // next\r\n"):
                    with self.subTest(tail=tail, value=value, gap=gap):
                        row = LIMIT + value
                        src = YES + "\n" + row + gap + tail
                        tree, _ = self.trees(src)
                        _, limit, operation = tree.statements
                        self.assertEqual((limit.source_text, operation.source_text), (row, tail))
                        self.assertEqual(len(limit.arguments), int(bool(value)))
                        self.check(src, None if value else MISSING, row)

    def test_distance_constraints(self):
        for value in ("1e500", "-1e500", "1e-500", "1e200 * 1e200", "2 + 1e500"):
            with self.subTest(value=value):
                src = f"{YES}\n{LIMIT} {value}"
                self.check(src, INVALID, value)
                self.check(src, INVALID, value, strict=False)
        for value, site in (("<= 2", "<="), ("2 > 1", ">"), ("3 4", "4")):
            self.check(f"{YES}\n{LIMIT} {value}", "validation.parse_error", site)
        self.check(f"{YES}\n{LIMIT} (4 + 2) / 2")

    def test_distance_requires_a_numeric_binding(self):
        use = LIMIT + " ABS(steps)"
        for definition in ('VARIABLE steps "text"', "VARIABLE steps 1 2", "VARIABLE steps 1e500",
                           "LAYER steps 11", "steps = COPY 4"):
            with self.subTest(definition=definition):
                self.check(f"{YES}\n{definition}\n{use}", INVALID, "steps")
        self.check(f"{YES}\nVARIABLE steps ENVIRONMENT\n{use}")
        branch = f"{YES}\n#IFDEF mode\nVARIABLE steps 1 2\n#ELSE\n"
        self.check(branch + f"VARIABLE steps 2\n#ENDIF\n{use}")
        self.check(branch + f'VARIABLE steps "text"\n#ENDIF\n{use}', INVALID, "steps")
        self.check(f"{YES}\n{use}\nVARIABLE STEPS 1 2", "semantic.variable.before_definition", "steps")

    def test_invalid_selector_does_not_enable_trace(self):
        limit = LIMIT + " 0"
        for head in (ENABLE, ALIAS):
            for selector, code in (('"YES"', INVALID), ("YES NO", "semantic.directive.argument_shape")):
                bad = head + " " + selector
                src = bad + "\n" + limit
                self.check_diagnostics(src, [(code, "error", 0, len(bad)),
                                             (REQUIRED, "error", len(bad) + 1, len(src))])

    def test_both_trace_spellings_share_one_setting(self):
        for mode in ("YES", "NO"):
            other = ALIAS + " " + mode
            self.check(f"{YES}\n{other}", DUPLICATE, other)
            self.check(f"{other}\n{YES}", DUPLICATE, YES)
            split = f"#IFDEF enabled\n{YES}\n#ELSE\n{other}\n#ENDIF"
            self.check(split)
            self.check(split + "\n" + YES, DUPLICATE, YES)

    def test_bad_distance_keeps_following_statement(self):
        for value, site in (("(3 + )", ")"), ("(1 AND 2)", "("), ("4\n+", "4")):
            for tail in (YES, "7 AREA > 2"):
                with self.subTest(value=value, tail=tail):
                    bad = LIMIT + " " + value
                    src = bad + " " + tail
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in ds], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    self.check(src, "validation.parse_error", site)
                    if os.getenv("SVRF_NATIVE_EXE"):
                        left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((right["type"], offsets(right)),
                                         (type(kept).__name__, (len(bad) + 1, len(src))))
