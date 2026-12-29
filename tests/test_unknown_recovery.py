"""An unclosed argument of an unknown preprocessor must not own the next statement."""

import json
import os

from svrf_parser import parse, parse_with_diagnostics
from svrf_parser.exceptions import ParseError
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


class UnknownRecoveryTests(CrossParserChecks):
    def roots(self, source, expected):
        tree, diagnostics = parse_with_diagnostics(source)
        self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in diagnostics], expected)
        results = [tree.to_dict()]
        if os.getenv("SVRF_NATIVE_EXE"):
            results.append(json.loads(self.native(source, "--ast", "--spans")))
            ds = json.loads(self.native(source, "--diagnostics"))
            self.assertEqual([(d["code"], d["start_offset"], d["end_offset"]) for d in ds], expected)
        return results

    def test_unclosed_group_keeps_declaration_and_assignment(self):
        for nl in ("\n", "\r\n", "\r"):
            for bad in ("#BAD(", "  #bad \t(", "#BAD((1 + 2)", "#BAD Flag (1 +", f"#BAD({nl}  (1 + 2)"):
                with self.subTest(nl=nl, bad=bad):
                    source = nl.join((bad, "LAYER A 1", "X = COPY A"))
                    head, opening = bad.index("#"), bad.index("(")
                    expected = [("parser.preprocessor.unknown", head, head + 4),
                                ("parser.parse_error", opening, opening + 1)]
                    for root in self.roots(source, expected):
                        error, layer, assignment = root["statements"]
                        self.assertEqual((error["type"], offsets(error)), ("ErrorNode", (head, len(bad))))
                        self.assertEqual((layer["type"], layer["name"], offsets(layer)),
                                         ("LayerDef", "A", (source.index("LAYER"), source.index("LAYER") + 9)))
                        self.assertEqual((assignment["type"], assignment["name"]), ("LayerAssignment", "X"))

    def test_enclosing_boundaries(self):
        source = ("#BAD(\n#DEFINE F\n#IFDEF F\n#BAD(\n#ELSE\n#BAD(\n#ENDIF\n"
                  "Check { \n#BAD(\nCOPY A\n#BAD(\n}\nX = COPY A")
        expected = []
        for i, char in enumerate(source):
            if char == "(":
                expected.extend([("parser.preprocessor.unknown", i - 4, i), ("parser.parse_error", i, i + 1)])
        for root in self.roots(source, expected):
            error, define, choice, rule, after = root["statements"]
            self.assertEqual((error["type"], define["type"], choice["type"]), ("ErrorNode", "Define", "IfDef"))
            for arm in ("then_body", "else_body"):
                self.assertEqual([n["type"] for n in choice[arm]], ["ErrorNode"])
            self.assertEqual([n["type"] for n in rule["body"]], ["ErrorNode", "UnaryOp", "ErrorNode"])
            self.assertEqual(after["name"], "X")

    def test_balanced_arguments_stay_in_the_directive(self):
        for arg in ("(1 +\n  (2 + 3))", "(\n  COPY A)", ' "("', " [ ( ]"):
            with self.subTest(arg=arg):
                source = "#BAD" + arg + "\nLAYER A 1"
                for root in self.roots(source, [("parser.preprocessor.unknown", 0, 4)]):
                    directive, layer = root["statements"]
                    self.assertEqual((directive["type"], offsets(directive)), ("Directive", (0, 4 + len(arg))))
                    self.assertEqual(layer["name"], "A")

    def test_strict_rejects_the_head_before_parsing_arguments(self):
        for bad in ("#BAD(", "#BAD(1 + 2)"):
            source = bad + "\nLAYER A 1"
            with self.assertRaisesRegex(ParseError, "Unknown preprocessor directive") as raised:
                parse(source, strict=True)
            self.assertEqual(raised.exception.token.offset, 0)
            if os.getenv("SVRF_NATIVE_EXE"):
                diag, = json.loads(self.native(source, "--strict", "--diagnostics", rc=1))
                self.assertEqual((diag["code"], diag["start_offset"], diag["end_offset"]),
                                 ("parser.preprocessor.unknown", 0, 4))
