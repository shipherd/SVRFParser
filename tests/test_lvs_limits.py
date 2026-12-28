"""Scalar and unlimited LVS maxima, including recovery at adjacent statements."""

import json
import os

from svrf_parser import ast, lvs_limits, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


PROPERTY = "LVS PROPERTY RESOLUTION MAXIMUM"
SIGNATURE = "LVS SIGNATURE MAXIMUM"
LIMITS = (PROPERTY, SIGNATURE)
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"


class LvsLimitsTests(CrossParserChecks):
    def test_exact_heads(self):
        self.assertEqual(lvs_limits.HEADS, {tuple(h.split()) for h in LIMITS})
        for head in LIMITS:
            for suffix in ("2 9", "::Result = COPY 3", " = COPY 3", " { COPY 3 }"):
                with self.subTest(head=head, suffix=suffix):
                    self.assertIsNone(match_tokens(list(Lexer(head + suffix).tokens()), 0))

    def test_fields_and_offsets(self):
        for head, raw in ((PROPERTY, "0"), (SIGNATURE, "1"), (PROPERTY, "12.0"),
                          (SIGNATURE, "2e3"), (PROPERTY, "aLl"), (SIGNATURE, "All")):
            for gap in (" ", " // split\r\n  "):
                with self.subTest(head=head, raw=raw, gap=gap):
                    row = gap.join([*head.lower().split(), raw])
                    src = "  " + row + " // end\n"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(row)))
                    field, = node.arguments
                    self.assertEqual((field.start_offset, field.end_offset), (2+len(row)-len(raw), 2+len(row)))
                    self.assertEqual(field.source_text, raw)
                    if raw.upper() == "ALL":
                        self.assertIsInstance(field, ast.GeometryOption)
                        self.assertEqual((field.kind, field.arguments), ("ALL", []))
                        self.assertEqual(list(lvs_limits.fields(node)), [])
                    else:
                        self.assertIsInstance(field, ast.NumberLiteral)
                        self.assertEqual(field.value, float(raw))

    def test_numeric_references(self):
        value = "All::Budget"
        expr = "All::Budget\n / 3"
        src = f"VARIABLE ALL::budget 9\n{PROPERTY} {value} {SIGNATURE}\n{expr}"
        tree, _ = self.trees(src)
        self.check(src)
        _, prop, sig = tree.statements
        ref, = prop.arguments
        self.assertEqual(list(lvs_limits.fields(prop)), [("scalar", ref)])
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual((ref.name, ref.source_text), ("ALL::BUDGET", value))
        self.assertEqual((ref.start_offset, ref.end_offset), (src.index(value), src.index(value)+len(value)))
        count, = sig.arguments
        self.assertIsInstance(count, ast.BinaryOp)
        self.assertEqual((count.op, count.source_text), ("/", expr))
        self.assertEqual((count.left.name, count.left.source_text), ("ALL::BUDGET", value))
        self.assertIn(value, SvrfPrinter().emit(tree))
        quoted = 'GroupA::"Case Limit"'
        tree, _ = self.trees(SIGNATURE + " (" + quoted + " + 1)")
        self.assertEqual(tree.statements[0].arguments[0].left.name, "GROUPA::Case Limit")
        self.assertIn(quoted, SvrfPrinter().emit(tree))
        src = f"VARIABLE Count::N 5\n{SIGNATURE} Count::N (3 AND 4) OR 5"
        tree, _ = self.trees(src)
        self.check(src)
        _, sig, op = tree.statements
        self.assertEqual((sig.arguments[0].source_text, op.source_text), ("Count::N", "(3 AND 4) OR 5"))

    def test_integer_bounds(self):
        self.check(f"{PROPERTY} (7 - 7)\n{SIGNATURE} +1")
        for head, raw in ((PROPERTY, "-1"), (PROPERTY, ".25"), (PROPERTY, "(4 - 5)"),
                          (SIGNATURE, "-3"), (SIGNATURE, "0"), (SIGNATURE, "1.2"),
                          (SIGNATURE, "(5 / 2)"), (SIGNATURE, "6 - 6")):
            with self.subTest(head=head, raw=raw):
                src = head + "\n" + raw
                self.trees(src)
                self.check(src, INVALID, raw)
                self.check(src, INVALID, raw, strict=False)
        for head, value in ((PROPERTY, "-7"), (SIGNATURE, "0"), (SIGNATURE, "9.25")):
            with self.subTest(head=head, value=value):
                self.check(f"VARIABLE Bound {value}\n{head} bOund", INVALID, "bOund")
        self.check(f"VARIABLE Bound 8\n{PROPERTY} Bound / 3", INVALID, "Bound / 3")
        self.check(f"VARIABLE All::Budget 0\n{SIGNATURE} All::Budget", INVALID, "All::Budget")
        self.check(SIGNATURE + " 3 / 0", "semantic.numeric.domain", "3 / 0")
        self.check(PROPERTY + " laterValue\nVARIABLE LATERVALUE 5",
                   "semantic.variable.before_definition", "laterValue")
        self.check(SIGNATURE + " unknownCount", "semantic.reference.scalar_undefined", "unknownCount")

    def test_property_limit_once_per_configuration(self):
        first, second = PROPERTY + " ALL", PROPERTY.lower() + "\n  6"
        code = "semantic.lvs_limits.duplicate_property_resolution"
        self.check(first + " " + second, code, second)
        self.check(f"{SIGNATURE} ALL\n{first}\n{SIGNATURE} 7")
        split = f"#IFDEF MODE\n{first}\n#ELSE\n{second}\n#ENDIF"
        self.trees(split)
        self.check(split)
        self.check(split + "\n" + first, code, first)
        partial = f"#IFDEF MODE\n{first}\n#ENDIF\n{second}"
        self.check(partial, code, second, strict=False, severity="warning")
        self.check(partial, code, second)

    def test_statement_boundaries(self):
        for head, operand in ((PROPERTY, " ALL"), (SIGNATURE, " 17")):
            self.check(head, MISSING, head)
            for tail in ("All = COPY 3", "All::Out = COPY 3", "ALL { COPY 3 }", "LAYER M1 3",
                         "3 AND 4", "(3 AND 4) OR 5", "AND 3 4", 'LAYOUT PATH "Mixed/Case.gds"'):
                for gap in (" ", " // gap\r\n"):
                    for field in ("", operand):
                        with self.subTest(head=head, tail=tail, gap=gap, field=field):
                            row = head + field
                            src = row + gap + tail
                            tree, _ = self.trees(src)
                            self.check(src, None if field else MISSING, row)
                            node, kept = tree.statements
                            self.assertEqual(len(node.arguments), int(bool(field)))
                            self.assertEqual((node.source_text, kept.source_text), (row, tail))
                            self.assertEqual((node.end_offset, kept.start_offset), (len(row), len(row + gap)))

    def test_malformed_fields(self):
        for head in LIMITS:
            for bad, token in (('"ALL"', '"ALL"'), ('"7"', '"7"'), ("3\n27", "27"),
                               ("ALL 8", "8"), ("ALL\nALL", "ALL"), ("2 ALL", "ALL"),
                               ("4 extra", "extra"), ("3,4", ","), ("All + 4", "+"),
                               ("(ALL)", "("), ('(5 + "7")', "("), ("Group::", "::")):
                with self.subTest(head=head, bad=bad):
                    self.check(head + " " + bad, SYNTAX, token)

    def test_recovery_preserves_following_statement(self):
        for bad in (SIGNATURE + " 7\n11", PROPERTY + " ALL extra", PROPERTY + ' "5"',
                    SIGNATURE + " (3 +", PROPERTY + " 7\n+", SIGNATURE + " 8 [ inner = COPY 2 ]"):
            for gap in (" ", "\n"):
                for tail in ("All::Kept = COPY 1", "All { COPY 2 }", "LAYER More 8", "2 AND 3",
                             SIGNATURE + " ALL"):
                    with self.subTest(bad=bad, gap=gap, tail=tail):
                        self.assert_recovery(bad, gap, tail)
        for bad in (PROPERTY + " Group::", SIGNATURE + " 13 extra::", PROPERTY + " 3 + Count::"):
            self.assert_recovery(bad, "\n", "Keep = COPY 1")
        self.assert_recovery(SIGNATURE + " 7 + $", " ", "3 AND 4")
        self.assert_recovery(PROPERTY + " (5 + )", " ", "LAYER Keep 8")

    def assert_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, diagnostics = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in diagnostics], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        self.assertEqual((error.start_offset, error.end_offset), (0, len(bad)))
        self.assertEqual((kept.start_offset, kept.end_offset), (len(bad + gap), len(src)))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad + gap), len(src))))
