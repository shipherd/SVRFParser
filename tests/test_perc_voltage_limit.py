"""PERC distance scalars, closed trace options and configuration checks."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, perc_voltage_limit
from svrf_parser.command_dictionary import COMMANDS, match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.typed_directives import argument_roles
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


LIMIT = "PERC VOLTAGE PROPAGATE DISTANCE LIMIT"
ENABLE = "PERC VOLTAGE TRACE DISTANCE ENABLE"
ALIAS = "PERC VOLTAGE DISTANCE TRACE ENABLE"
YES = ENABLE + " YES"
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
REQUIRED = "semantic.perc.voltage_trace_required"
DUPLICATE = "semantic.perc.duplicate_voltage_trace"


class PercVoltageLimitTests(CrossParserChecks):
    def test_exact_heads_and_closed_choices(self):
        self.assertEqual(perc_voltage_limit.HEADS, {tuple(LIMIT.split())})
        for head in (LIMIT, ENABLE, ALIAS):
            self.assertIsNone(match_tokens(list(Lexer(head + "X").tokens()), 0))
        for head in (ENABLE, ALIAS):
            self.assertEqual(COMMANDS[head].route, "closed")
            for mode in ("Yes", "nO"):
                row = head.lower().replace(" ", "\n") + "\n" + mode
                src = row + " LAYER VoltWire 37"
                tree, _ = self.trees(src)
                self.check(src)
                option, layer = tree.statements
                self.assertEqual((option.keywords, option.arguments), (head.split(), [mode.upper()]))
                self.assertEqual((option.start_offset, option.end_offset), (0, len(row)))
                self.assertEqual(layer.source_text, "LAYER VoltWire 37")
            self.check(head, MISSING, head)
            for field in (" MAYBE", ' "YES"'):
                self.check(head + field, INVALID, head + field)
            self.check(head + " YES NO", "semantic.directive.argument_shape", head + " YES NO")

    def test_wrapped_scalar_and_spans(self):
        for gap in (" ", " // wrap\r\n   "):
            row = gap.join([*LIMIT.lower().split(), "0"])
            src = "  " + row + gap + ALIAS + " yes"
            tree, _ = self.trees(src)
            self.check(src)
            node, option = tree.statements
            self.assertIsInstance(node, ast.Directive)
            self.assertEqual(node.keywords, LIMIT.split())
            self.assertEqual((node.start_offset, node.end_offset), (2, 2 + len(row)))
            field, = node.arguments
            self.assertIsInstance(field, ast.NumberLiteral)
            self.assertEqual(field.value, 0)
            self.assertEqual((field.start_offset, field.end_offset), (src.index("0"), 2 + len(row)))
            self.assertEqual(option.source_text, ALIAS + " yes")

    def test_scalar_references_and_domain(self):
        prefix = YES + "\nVARIABLE Perc::steps 18\n"
        src = prefix + LIMIT + " Perc::steps /\n 3"
        tree, _ = self.trees(src)
        self.check(src)
        node = tree.statements[-1]
        expr, = node.arguments
        self.assertEqual(list(argument_roles(perc_voltage_limit, tuple(node.keywords), node)), [("scalar", expr)])
        self.assertIsInstance(expr, ast.BinaryOp)
        self.assertEqual((expr.left.name, expr.left.source_text), ("PERC::STEPS", "Perc::steps"))
        self.assertEqual((expr.start_offset, expr.end_offset), (src.rindex("Perc::steps"), len(src)))
        quoted = 'Trace::"Mixed Name"'
        tree, _ = self.trees(YES + "\n" + LIMIT + " 2 * " + quoted)
        ref = tree.statements[-1].arguments[0].right
        self.assertEqual((ref.name, ref.source_text), ("TRACE::Mixed Name", quoted))
        for value in ("-4", "2.125", "(9 / 2)", "Perc::steps - 20"):
            src = prefix + LIMIT + " " + value
            self.trees(src)
            self.check(src, INVALID, value)
            self.check(src, INVALID, value, strict=False)
        self.check(YES + "\nVARIABLE hops 0.5\n" + LIMIT + " hops", INVALID, "hops")
        self.check(prefix + LIMIT + " 4 / 0", "semantic.numeric.domain", "4 / 0")
        self.check(prefix + LIMIT + " unknownHops", "semantic.reference.scalar_undefined", "unknownHops")
        self.check(prefix + LIMIT + " futureHops\nVARIABLE FUTUREHOPS 8",
                   "semantic.variable.before_definition", "futureHops")

    def test_trace_setting_by_configuration(self):
        limit = LIMIT + " 12"
        alternate = ALIAS + " YES"
        disabled = ALIAS + " NO"
        self.check(limit, REQUIRED, limit, strict=False)
        self.check(disabled + "\n" + limit, REQUIRED, limit)
        self.check(YES + "\n" + disabled, DUPLICATE, disabled, strict=False)
        self.check(alternate + " " + alternate, DUPLICATE, alternate)
        branch = "#IFDEF probes\n" + YES + "\n"
        self.check(branch + "#ELSE\n" + alternate + "\n#ENDIF\n" + limit)
        self.check(branch + "#ELSE\n" + limit + "\n#ENDIF", REQUIRED, limit, strict=False)
        self.check(branch + "#ENDIF\n#IFDEF probes\n" + limit + "\n#ENDIF")
        self.check(branch + "#ENDIF\n" + limit, REQUIRED, limit, strict=False, severity="warning")
        self.check(branch + "#ENDIF\n" + disabled, DUPLICATE, disabled, strict=False, severity="warning")

    def test_statement_boundaries(self):
        for gap in (" ", "\n"):
            for tail in ("Limit::out = COPY 49", "Voltage { COPY 27 }", "1 AND 2", "(5 OR 6) AND 4",
                         "LAYER TrackB 42", "PERC REPORT Options/Net.rpt"):
                for field in ("", " 6"):
                    with self.subTest(gap=gap, tail=tail, field=field):
                        row = LIMIT + field
                        src = YES + "\n" + row + gap + tail
                        tree, _ = self.trees(src)
                        _, node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))
                        self.assertEqual((node.end_offset, kept.start_offset),
                                         (len(YES + "\n" + row), len(src) - len(tail)))
                        if field:
                            self.check(src)
                        else:
                            self.assertEqual(node.arguments, [])
                            self.check(src, MISSING, LIMIT)

    def test_invalid_fields_and_recovery(self):
        for field, site in (('"8"', '"8"'), ('(5 + "N")', "("), ("9\n11", "11"), ("7 um", "um"),
                            ("6 [ temp = COPY 2 ]", "["), ("scale::", "::"), ("(4 +", "(")):
            bad = LIMIT + " " + field
            self.check(bad, "validation.parse_error", site)
            for tail in ("Layer::kept = COPY 7", "LAYER TrackC 13", ALIAS + " YES"):
                with self.subTest(field=field, tail=tail):
                    src = bad + "\n" + tail
                    tree, diagnostics = parse_with_diagnostics(src)
                    self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((right["type"], offsets(right)),
                                         (type(kept).__name__, (len(bad) + 1, len(src))))
