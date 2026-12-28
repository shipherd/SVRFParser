"""Numeric report scales, statement ownership and guarded settings."""

import json
import os

from svrf_parser import ast, drc_measure_scale, parse_with_diagnostics, result_magnification
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from svrf_parser.printer import SvrfPrinter
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


DENSITY = "DRC MAGNIFY DENSITY"
NAR = "DRC MAGNIFY NAR"
HEADS = (DENSITY, NAR)
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
DUPLICATE = "semantic.results.duplicate"


class DrcMeasureScaleTests(CrossParserChecks):
    def test_exact_heads_and_separate_results(self):
        self.assertEqual(drc_measure_scale.HEADS, {tuple(h.split()) for h in HEADS})
        for head in HEADS:
            for suffix in ("2 7", "::out = COPY 1", " = COPY 1", " { COPY 2 }"):
                with self.subTest(head=head, suffix=suffix):
                    self.assertIsNone(match_tokens(list(Lexer(head + suffix).tokens()), 0))
        src = f"{DENSITY} 1.5 DRC MAGNIFY RESULTS X 2 Y 3 {NAR} .75"
        tree, _ = self.trees(src)
        self.check(src)
        density, output, ratio = tree.statements
        self.assertEqual(tuple(output.keywords), result_magnification.GLOBAL)
        self.assertEqual([option.kind for option in output.arguments], ["X", "Y"])
        self.assertEqual([n.arguments[0].value for n in (density, ratio)], [1.5, .75])

    def test_literals_and_comments(self):
        for head in HEADS:
            for raw, gap in ((".0625", " "), ("7E-3", " // split\r\n  "), ("12", " /* gap */ ")):
                with self.subTest(head=head, raw=raw):
                    row = gap.join([*head.lower().split(), raw])
                    src = "  " + row + " // tail\n"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (head.split(), row))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(row)))
                    field, = node.arguments
                    self.assertEqual(list(drc_measure_scale.fields(node)), [("scalar", field)])
                    self.assertIsInstance(field, ast.NumberLiteral)
                    self.assertEqual((field.value, field.source_text), (float(raw), raw))
                    self.assertEqual((field.start_offset, field.end_offset), (src.index(raw), 2+len(row)))

    def test_grouped_left_operand_continues_arithmetic(self):
        for head in HEADS:
            for op in ("+", "-", "*", "/", "^"):
                with self.subTest(head=head, op=op):
                    expr = f"(ScaleVal + 2) {op} 2"
                    src = f"VARIABLE ScaleVal 4\n{head} {expr}\nKeep = COPY 1"
                    tree, _ = self.trees(src)
                    self.check(src)
                    _, directive, kept = tree.statements
                    value, = directive.arguments
                    self.assertIsInstance(value, ast.BinaryOp)
                    self.assertEqual((value.op, value.source_text), (op, expr))
                    self.assertEqual(kept.source_text, "Keep = COPY 1")

    def test_scalar_tree_and_spelling(self):
        name = 'Drc::"Scale Value"'
        call = f"max({name}, .125)"
        expr = call + " // divisor\r\n / (2 + .5)"
        src = f"VARIABLE {name} .5\n{DENSITY} {name} {NAR}\n{expr}"
        tree, _ = self.trees(src)
        self.check(src)
        _, first, second = tree.statements
        ref, = first.arguments
        self.assertIsInstance(ref, ast.LayerRef)
        self.assertEqual((ref.name, ref.source_text), ("DRC::Scale Value", name))
        value, = second.arguments
        self.assertEqual(list(drc_measure_scale.fields(second)), [("scalar", value)])
        self.assertIsInstance(value, ast.BinaryOp)
        self.assertEqual((value.op, value.source_text), ("/", expr))
        self.assertEqual((value.start_offset, value.end_offset), (src.index(call), len(src)))
        self.assertIsInstance(value.left, ast.FuncCall)
        self.assertEqual((value.left.name, value.left.source_text), ("MAX", call))
        nested, minimum = value.left.args
        self.assertEqual((nested.name, nested.source_text, nested.start_offset), (ref.name, name, src.rindex(name)))
        self.assertEqual((minimum.value, value.right.op, value.right.source_text), (.125, "+", "(2 + .5)"))
        self.assertEqual(SvrfPrinter().emit(tree).count(name), 2)
        src = f"VARIABLE Count::Gain 4\n{NAR} Count::Gain (5 AND 6) OR 2"
        tree, _ = self.trees(src)
        self.check(src)
        _, scale, op = tree.statements
        self.assertEqual((scale.arguments[0].source_text, op.source_text), ("Count::Gain", "(5 AND 6) OR 2"))

    def test_positive_numeric_expressions(self):
        for head in HEADS:
            for expr in ("+.5", "1 / 8", "abs(-2) * .5", "MIN(8, SQRT(4)) ^ 2 % 3",
                         "ceil(.3) + floor(1.4) - trunc(.2)", "!0 + ~0"):
                with self.subTest(head=head, expr=expr):
                    src = head + " " + expr
                    self.trees(src)
                    self.check(src)
            for expr in ("0", "-.25", "(3 - 3)", "1 - 2.5", "floor(.7)", "2 % 2", "1e500"):
                with self.subTest(head=head, expr=expr):
                    src = head + "\n" + expr
                    self.trees(src)
                    self.check(src, INVALID, expr)
                    self.check(src, INVALID, expr, strict=False)
            for expr, code in (("1 / 0", "domain"), ("SQRT(-1)", "domain"), ("MAX(1)", "arity"),
                               ("OtherFn(4)", "function"), ("(1 || 2)", "expression")):
                with self.subTest(head=head, expr=expr):
                    self.check(head + " " + expr, "semantic.numeric." + code, expr)

    def test_scoped_variables(self):
        for head in HEADS:
            self.check(f"VARIABLE factor .625\n{head} FACTOR * 2")
            self.check(f"VARIABLE factor 0\n{head} fActor", INVALID, "fActor")
            self.check(f"VARIABLE DRC::bias 2\n{head} 1 - Drc::bias", INVALID, "1 - Drc::bias")
            self.check(f"VARIABLE Gain 0\n{head} 2 / Gain", "semantic.numeric.domain", "2 / Gain")
            self.check(f"{head} Late\nVARIABLE LATE 3", "semantic.variable.before_definition", "Late")
            self.check(head + " unknownScale", "semantic.reference.scalar_undefined", "unknownScale")
            self.check(head + " unknownScale", "semantic.reference.scalar_undefined", "unknownScale",
                       strict=False, severity="warning")

    def test_independent_configuration_limits(self):
        for head in HEADS:
            first, second = head + " .1", head.lower() + "\n 3"
            self.check(first + " " + second, DUPLICATE, second)
            split = f"#IFDEF FLAG\n{first}\n#ELSE\n{second}\n#ENDIF"
            self.trees(split)
            self.check(split)
            self.check(split + "\n" + first, DUPLICATE, first, strict=False)
            partial = f"#IFDEF FLAG\n{first}\n#ENDIF\n{second}"
            self.check(partial, DUPLICATE, second, strict=False, severity="warning")
            self.check(partial, DUPLICATE, second)

    def test_statement_boundaries(self):
        for head in HEADS:
            self.check(head, MISSING, head)
            for tail in ("Drc::out = COPY 1", "R { COPY 1 }", "LAYER New 3", "AND 4 5",
                         "4 AND 5", "(4 AND 5) OR 6", "4 AREA < 1", "(4 AND 5) PERIMETER > 2",
                         "4 COPY", "COPY 4", "[ PROPERTY P ]", "DRC MAGNIFY RESULTS 2"):
                for gap in (" ", " // split\r\n  "):
                    for operand in ("", " .25"):
                        with self.subTest(head=head, tail=tail, gap=gap, operand=operand):
                            row = head + operand
                            src = row + gap + tail
                            tree, _ = self.trees(src)
                            self.check(src, None if operand else MISSING, row)
                            node, kept = tree.statements
                            self.assertEqual(len(node.arguments), int(bool(operand)))
                            self.assertEqual((node.source_text, kept.source_text), (row, tail))
                            self.assertEqual((node.end_offset, kept.start_offset), (len(row), len(row+gap)))

    def test_malformed_values(self):
        for head in HEADS:
            for bad, site in (('"2"', '"2"'), ('(2 + "3")', "("), ("1\n27", "27"), ("X 3", "3"),
                              ("2 PLACE", "PLACE"), ("2,3", ","), ("4 extra", "extra"), ("4 [ 5 ]", "["),
                              ("2 // split\n+", "2"), ("(2 + )", ")"), ("Gain::", "::")):
                with self.subTest(head=head, bad=bad):
                    self.check(head + " " + bad, "validation.parse_error", site)

    def test_malformed_recovery(self):
        for bad in (DENSITY + " (3 +", NAR + " 4\n+", DENSITY + ' "2"', NAR + " .2\n4",
                    DENSITY + " 2 [ inner = COPY 3 ]", NAR + " (2 + )"):
            for gap in (" ", "\n"):
                for tail in ("Drc::kept = COPY 2", "K { COPY 5 }", "LAYER More 4", "5 AND 6", NAR + " 2"):
                    with self.subTest(bad=bad, gap=gap, tail=tail):
                        self.assert_recovery(bad, gap, tail)
        for bad in (NAR + " Mixed::", DENSITY + " 3 + ns::", NAR + " 4 extra:"):
            self.assert_recovery(bad, "\n", "Kept = COPY 2")
        self.assert_recovery(DENSITY + " 2 + $", " ", "4 AND 5")
        self.assert_recovery(NAR + " 3 (inner = COPY 2)", " ", "4 AREA < 1")

    def assert_recovery(self, bad, gap, tail):
        src = bad + gap + tail
        tree, ds = parse_with_diagnostics(src)
        self.assertEqual([d.code for d in ds], ["parser.parse_error"])
        error, kept = tree.statements
        self.assertIsInstance(error, ast.ErrorNode)
        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
        self.assertEqual((error.start_offset, error.end_offset), (0, len(bad)))
        self.assertEqual((kept.start_offset, kept.end_offset), (len(bad+gap), len(src)))
        if os.getenv("SVRF_NATIVE_EXE"):
            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
            self.assertEqual((right["type"], offsets(right)), (type(kept).__name__, (len(bad+gap), len(src))))
