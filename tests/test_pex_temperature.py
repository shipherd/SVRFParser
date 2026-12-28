"""Temperature lists, coefficient ranges, scalar roles and statement boundaries."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from svrf_parser.command_dictionary import match_tokens
from svrf_parser.lexer import Lexer
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PEX EXTRACT TEMPERATURE"
SYNTAX = "validation.parse_error"


class PexTemperatureTests(CrossParserChecks):
    def test_signed_lists(self):
        gap = " // split\r\n  "
        values = ["-7.25e1", "-.625", "0", "+6", "42.5", "-26", "42.5"]
        body = gap.join(["pEx", "Extract", "TEMPERATURE", *values])
        src = "  " + body
        self.check(src)
        tree, _ = self.trees(src)
        node, = tree.statements
        self.assertIsInstance(node, ast.Directive)
        self.assertEqual(node.keywords, HEAD.split())
        self.assertEqual((node.start_offset, node.end_offset, node.source_text), (2, len(src), body))
        for field, raw in zip(node.arguments, values, strict=True):
            self.assertEqual(field.source_text, raw)
            if raw.startswith("+"):
                self.assertIsInstance(field, ast.UnaryOp)
                self.assertEqual((field.op, field.operand.value), ("+", float(raw)))
            else:
                self.assertIsInstance(field, ast.NumberLiteral)
                self.assertEqual(field.value, float(raw))

    def test_coefficient_range(self):
        for gap in (" ", "\n", " // split\r\n "):
            body = gap.join(["rAnGe", "-12.75", "-2", "+4.5e1"])
            src = HEAD + gap + "31" + gap + body
            self.check(src)
            tree, _ = self.trees(src)
            nominal, option = tree.statements[0].arguments
            self.assertEqual((nominal.value, nominal.source_text), (31, "31"))
            self.assertIsInstance(option, ast.GeometryOption)
            self.assertEqual((option.kind, option.source_text), ("RANGE", body))
            self.assertEqual((option.start_offset, option.end_offset), (src.index(body), len(src)))
            self.assertEqual([v.source_text for v in option.arguments], ["-12.75", "-2", "+4.5e1"])
        for body in ("-8", "9.4 12", "-6 0 14 -19", "18 RANGE 90 0 -11"):
            self.check(HEAD + " " + body)
            self.trees(HEAD + " " + body)
        for values in (["- 9", "0", "+ 18"], ["- 7", "- 4", "- 1"], ["4 + 3", "11", "21 - 2"]):
            src = HEAD + " 11 RANGE " + " ".join(values)
            self.check(src)
            tree, _ = self.trees(src)
            option = tree.statements[0].arguments[1]
            self.assertEqual([v.source_text for v in option.arguments], values)

    def test_scalar_expressions(self):
        prefix = "VARIABLE Range::Nom 16\nVARIABLE stepA 3\n"
        src = prefix + HEAD + " Range::nom + 2 * stepA\nRange -stepA (stepA - 2) Range::nom\n/ 2"
        self.check(src)
        tree, _ = self.trees(src)
        nominal, option = tree.statements[-1].arguments
        self.assertIsInstance(nominal, ast.BinaryOp)
        self.assertEqual((nominal.op, nominal.left.name, nominal.right.op), ("+", "RANGE::NOM", "*"))
        self.assertEqual(nominal.source_text, "Range::nom + 2 * stepA")
        a, b, c = option.arguments
        self.assertEqual([a.op, b.op, c.op], ["-", "-", "/"])
        self.assertEqual([a.source_text, b.source_text, c.source_text], ["-stepA", "(stepA - 2)", "Range::nom\n/ 2"])
        self.assertEqual((a.operand.name, b.left.name, c.left.name), ("STEPA", "STEPA", "RANGE::NOM"))
        src = prefix + HEAD + " stepA-2 -stepA +stepA 5 / 2 (stepA + 9) sqrt(4)"
        self.check(src)
        tree, _ = self.trees(src)
        self.assertEqual([f.source_text for f in tree.statements[-1].arguments],
                         ["stepA-2", "-stepA", "+stepA", "5 / 2", "(stepA + 9)", "sqrt(4)"])
        tree, _ = self.trees(HEAD + ' range::"Cool Side" (deck::"Hot Side" + 2)')
        first, last = tree.statements[0].arguments
        self.assertEqual((first.name, last.left.name), ("RANGE::Cool Side", "DECK::Hot Side"))

    def test_scalar_diagnostics(self):
        for body in ("MissingA", "18 MissingA 41", "12 RANGE (MissingA + 2) 10 20", "4 RANGE 0 1 MissingA"):
            self.check(HEAD + " " + body, "semantic.reference.scalar_undefined", "MissingA")
        self.check(HEAD + " 5 RANGE 0 laterA 12\nVARIABLE LATERA 7", "semantic.variable.before_definition", "laterA")
        self.check(HEAD + " 2 (7 / 0)", "semantic.numeric.domain", "(7 / 0)")
        self.check("VARIABLE denA 0\n" + HEAD + " 6 RANGE -8 2 9 / denA", "semantic.numeric.domain", "9 / denA")
        for tail in ("", "\nLAYER More 49"):
            self.trees(HEAD + tail)
            self.check(HEAD + tail, "semantic.directive.missing_argument", HEAD)

    def test_duplicate_statements(self):
        first, second = HEAD + " -14 18", HEAD + " 31 RANGE -41 8 72"
        self.check("#IFDEF ModeA\n" + first + "\n#ELSE\n" + second + "\n#ENDIF")
        src = first + "\n" + second
        self.check(src, "semantic.pex.duplicate_temperature", second, strict=False, severity="warning")
        self.check(src, "semantic.pex.duplicate_temperature", second)

    def test_false_heads(self):
        for tail in ("TEMPERATURES 4", '"TEMPERATURE" 7', "Temperature:2", "Temperature::Nom"):
            self.assertIsNone(match_tokens(list(Lexer("PEX EXTRACT " + tail).tokens()), 0))
        for tail in ("Temperature = COPY Base", "Temperature::Out = COPY Base", "TEMPERATURE { COPY Base }"):
            src = "PEX EXTRACT " + tail
            self.assertIsNone(match_tokens(list(Lexer(src).tokens()), 0))
            tree, _ = self.trees(src)
            generic, kept = tree.statements
            self.assertEqual((generic.source_text, kept.source_text), ("PEX EXTRACT", tail))

    def test_adjacent_statements(self):
        for body in ("31", "-8 17 -4", "2 RANGE -17 2 39"):
            row = HEAD + " " + body
            for tail in ("Range = COPY Rail", "Range::Out = COPY Rail", "Range { COPY Rail }", "Range AND Rail",
                         "Post AND Rail", "AND Post Rail", "(Post) AND Rail", "1 AND Rail", "LAYER More 49",
                         "PEX EXTRACT SINGLE BIN YES", HEAD + " 41"):
                for gap in (" ", "\n"):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        tree, _ = self.trees(row + gap + tail)
                        node, kept = tree.statements
                        self.assertEqual((node.source_text, kept.source_text), (row, tail))
                        self.assertEqual((node.end_offset, kept.start_offset), (len(row), len(row+gap)))

    def test_invalid_fields(self):
        for body, site in (
            ("RANGE -1 0 1", "RANGE"), ("14 RANGE", ""), ("8 RANGE 1", ""), ("-1 RANGE 0 9", ""),
            ("14 RANGE 1 2 3 4", "4"), ("14 RANGE 1 2 3 RANGE 4 5 6", "RANGE"),
            ("14 15 RANGE 4 7 8", "RANGE"), ("4 RANGE 2 RANGE 3 4", "RANGE"),
            ('"25"', '"25"'), ('1 RANGE -2 ("5") 9', "("), ("14 (RANGE)", "("),
            ("7, 19", ","), ("13 RANGE -2 5 +", "+"), ("2 RANGE 7 8 [ A = 2 ]", "["),
            ("deck::", "::"), ("7 RANGE 1 2 bad:", ":"),
        ):
            with self.subTest(body=body):
                self.check(HEAD + " " + body, SYNTAX, site)

    def test_recovery(self):
        for body, site in (("7 RANGE -2 4", None), ("7 RANGE -2 4 8 16", "16"),
                           ("8 RANGE -2 [ X = 5 ]", "["), ("10 RANGE -1 2 7 /", "7"),
                           ("9 RANGE 1 2 (T + )", ")"), ("deck::", "::"), ("9 * bank::", "::")):
            bad = HEAD + " " + body
            for tail in ("Out = COPY Rail", "Range::Out = COPY Rail", "GuardA { COPY Rail }",
                         "Post AND Rail", "LAYER More 49", HEAD + " 42"):
                for gap in (("\n",) if body.endswith(":") else (" ", "\n")):
                    with self.subTest(body=body, tail=tail, gap=gap):
                        src = bad + gap + tail
                        pos = bad.rindex(site) if site else len(bad + gap)
                        stop = pos + len(site or tail.split()[0].split("::")[0])
                        self.check_diagnostics(src, [(SYNTAX, "error", pos, stop)])
                        tree, ds = parse_with_diagnostics(src)
                        issue, = ds
                        self.assertEqual((issue.code, issue.start_offset, issue.end_offset),
                                         ("parser.parse_error", pos, stop))
                        error, kept = tree.statements
                        self.assertIsInstance(error, ast.ErrorNode)
                        self.assertEqual((error.source_text, kept.source_text), (bad, tail))
                        if os.getenv("SVRF_NATIVE_EXE"):
                            left, right = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                            self.assertEqual((left["type"], offsets(left)), ("ErrorNode", (0, len(bad))))
                            self.assertEqual((right["type"], offsets(right)),
                                             (type(kept).__name__, (len(bad+gap), len(src))))
