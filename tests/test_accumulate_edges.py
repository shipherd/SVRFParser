"""Distinguish the ACCUMULATE operation from the base ratio's output flag."""

import json
import os

from svrf_parser import parse
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks


HEAD = "NET AREA RATIO ACCUMULATE"
INPUTS = ("LAYER A 1\nLAYER B 2\nCONNECT A B\n"
          "X = NET AREA RATIO A > 0 [AREA(A)] ACCUMULATE\n"
          "Y = NET AREA RATIO B > 0 [AREA(B)] ACCUMULATE\n")
COMMAND = HEAD + " Y X [VALUE(X) / VALUE(Y)] > 0"


class AccumulateEdges(CrossParserChecks):
    def test_input_order_is_independent_of_value_order(self):
        src = INPUTS + "Z = " + COMMAND
        tree, _ = self.trees(src)
        self.check(src)
        op = tree.statements[-1].expression
        self.assertEqual(op.op, HEAD)
        self.assertEqual([v.name for v in op.operands], ["Y", "X"])
        expr, = op.modifiers[0].items
        self.assertEqual((expr.op, expr.left.args[0].name, expr.right.args[0].name), ("/", "X", "Y"))

    def test_required_formula_and_no_base_options(self):
        prefix = INPUTS + "Z = "
        missing = HEAD + " Y X > 0"
        self.check(prefix + missing, "semantic.ratio.formula", missing)
        for option in ("ACCUMULATE", "RDB ONLY stats"):
            with self.subTest(option=option):
                self.check(prefix + COMMAND + " " + option, "semantic.ratio.option", option)

    def test_wrapped_inputs(self):
        for inputs in (" Y\nX", "\nY X", "\nY\nX"):
            with self.subTest(inputs=inputs):
                command = HEAD + inputs + "\n> 0\n[VALUE(X) / VALUE(Y)]"
                src = INPUTS + "Z = " + command + "\nNext { COPY Z }"
                tree, _ = self.trees(src)
                self.check(src)
                result, following = tree.statements[-2:]
                self.assertEqual(result.expression.source_text, command)
                self.assertEqual([v.name for v in result.expression.operands], ["Y", "X"])
                self.assertEqual(following.name, "NEXT")

    def test_conditional_formula_only(self):
        choice = "#IFDEF F\n[VALUE(Y)]\n#ELSE\n[VALUE(X) +\n VALUE(Y)]\n#ENDIF"
        for fields in ("> 0\n" + choice, choice + "\n> 0"):
            with self.subTest(constraint_first=fields.startswith(">")):
                command = HEAD + " Y\nX\n" + fields
                src = INPUTS + "Z = " + command + "\nNext { COPY Z }"
                tree, _ = self.trees(src)
                self.check(src)
                result, following = tree.statements[-2:]
                self.assertEqual(result.expression.source_text, command)
                branch, = result.expression.modifiers
                self.assertEqual(branch.then_body[0].text, "[VALUE(Y)]")
                self.assertEqual(branch.else_body[0].text, "[VALUE(X) + VALUE(Y)]")
                self.assertEqual(following.name, "NEXT")

    def test_preserve_following_statements(self):
        assignment = "V = " + HEAD + " X Y > 0 [VALUE(X)]"
        tree, _ = self.trees(assignment + " CONNECT A")
        result, connect = tree.statements
        self.assertEqual(result.source_text, assignment)
        self.assertEqual(connect.source_text, "CONNECT A")
        tree, _ = self.trees("R { " + assignment + " COPY V }")
        result, copy = tree.statements[0].body
        self.assertEqual((result.source_text, copy.op), (assignment, "COPY"))

    def test_incomplete_command_leaves_next_line_intact(self):
        for suffix, tail in ((" X", "W = COPY X"), (" X", "X NOT INSIDE Y"),
                             (" X Y > 0", "#IFDEF F\nCOPY Y\n#ENDIF")):
            with self.subTest(tail=tail):
                command = HEAD + suffix
                tree, _ = self.trees("R {\nV = " + command + "\n" + tail + "\n}")
                result, following = tree.statements[0].body
                self.assertEqual((result.expression.source_text, following.source_text), (command, tail))

    def recovered(self, src):
        with self.assertRaises(ParseError):
            parse(src, strict=True)
        roots = [parse(src).to_dict(False)]
        if os.getenv("SVRF_NATIVE_EXE"):
            self.native(src, "--strict", "--ast", rc=1)
            roots.append(json.loads(self.native(src, "--ast")))
        return roots

    def test_bad_conditional_formula_stops_at_endif(self):
        for formula in ("[VALUE(X)", "[VALUE(X) + ]"):
            with self.subTest(formula=formula):
                src = ("Z = " + HEAD + " X Y > 0\n#IFDEF F\n" + formula +
                       "\n#ELSE\n[VALUE(Y)]\n#ENDIF\nNext { COPY Z }")
                for root in self.recovered(src):
                    bad, following = root["statements"]
                    self.assertEqual((bad["type"], following["name"]), ("ErrorNode", "NEXT"))

    def test_bad_formula_preserves_else_and_next_rule(self):
        src = ("#IFDEF F\nZ = " + HEAD + " X Y > 0 [VALUE(X) + ]\n"
               "#ELSE\nZ = " + COMMAND + "\n#ENDIF\nNext { COPY Z }")
        for root in self.recovered(src):
            branch, following = root["statements"]
            bad, = branch["then_body"]
            good, = branch["else_body"]
            self.assertEqual(bad["type"], "ErrorNode")
            self.assertEqual(good["expression"]["op"], HEAD)
            self.assertEqual(following["name"], "NEXT")
