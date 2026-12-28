"""Physical unit factors, numeric scales and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics, unit_scales
from svrf_parser.expression_contexts import annotate_expression_contexts
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


FACTORS = {
    "CAPACITANCE": "aF fF pF nF uF mF F kF megF gF tF",
    "LENGTH": "u mil mm cm inch m",
    "INDUCTANCE": "aH fH pH nH uH mH H kH megH gH tH",
    "RESISTANCE": "aohm fohm pohm nohm uohm mohm ohm kohm megohm gohm tohm",
}
INVALID = "semantic.directive.invalid_value"
MISSING = "semantic.directive.missing_argument"
SYNTAX = "validation.parse_error"
DUPLICATE = "semantic.unit_scales.duplicate"


class UnitScalesTests(CrossParserChecks):
    def test_factor_fields(self):
        self.assertEqual(unit_scales.HEADS, {("UNIT", quantity) for quantity in FACTORS})
        for quantity, factors in FACTORS.items():
            for factor in factors.split():
                with self.subTest(quantity=quantity, factor=factor):
                    prefix = "uNiT /* head */\r\n " + quantity.lower() + " // scale\n  "
                    body = prefix + factor
                    src = "  " + body + " // done"
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    self.assertIsInstance(node, ast.Directive)
                    self.assertEqual((node.keywords, node.source_text), (["UNIT", quantity], body))
                    self.assertEqual((node.start_offset, node.end_offset), (2, 2+len(body)))
                    arg, = node.arguments
                    self.assertIsInstance(arg, ast.GeometryOption)
                    self.assertEqual((arg.kind, arg.arguments, arg.source_text), (factor.upper(), [], factor))
                    self.assertEqual((arg.start_offset, arg.end_offset), (2+len(prefix), 2+len(body)))
                    self.assertEqual(list(unit_scales.fields(node)), [("literal", arg)])

    def test_abbreviations_only_in_head(self):
        for short, quantity, symbol in (("CaP", "CAPACITANCE", "gF"), ("rEs", "RESISTANCE", "kOhM")):
            with self.subTest(short=short):
                body = "unit // quantity\n " + short + " " + symbol
                src = body + "\n" + short + " = COPY 24"
                tree, _ = self.trees(src)
                self.check(src)
                node, kept = tree.statements
                self.assertEqual((node.keywords, node.source_text), (["UNIT", quantity], body))
                arg, = node.arguments
                self.assertEqual((arg.kind, arg.source_text), (symbol.upper(), symbol))
                self.assertEqual(kept.name, short.upper())
                self.check(body + "\nUNIT " + quantity + " 3.25", DUPLICATE, "UNIT " + quantity + " 3.25")

    def test_head_does_not_consume_definition(self):
        for word in (*FACTORS, "CAP", "RES"):
            for suffix in ("::Inner = COPY 4", " = COPY 4", " { COPY 3 }"):
                with self.subTest(word=word, suffix=suffix):
                    tail = word + suffix
                    tree, _ = self.trees("UNIT " + tail)
                    first, kept = tree.statements
                    self.assertEqual((first.keywords, kept.source_text), (["UNIT"], tail))

    def test_numeric_fields(self):
        for quantity in FACTORS:
            numbers = (".001", "1.0", "10e-7", "1E-9", ".01e-10", "0.1E-14", "1.00e-18")
            if quantity != "INDUCTANCE":
                numbers = ("2.75e+2", "23", ".037", "5E-32")
            for number in numbers:
                with self.subTest(quantity=quantity, number=number):
                    value = "+ /* numeric */\n " + number
                    prefix = "unit " + quantity + "\n "
                    src = prefix + value
                    tree, _ = self.trees(src)
                    self.check(src)
                    node, = tree.statements
                    arg, = node.arguments
                    self.assertIsInstance(arg, ast.NumberLiteral)
                    self.assertEqual((arg.value, arg.source_text), (float(number), value))
                    self.assertEqual((arg.start_offset, arg.end_offset), (len(prefix), len(src)))
                    self.assertEqual(list(unit_scales.fields(node)), [("scalar", arg)])
                    self.assertEqual(annotate_expression_contexts(tree).semantic_context_for(arg), "scalar")

    def test_limits(self):
        for quantity in FACTORS:
            title = "UNIT " + quantity
            self.check(title, MISSING, title)
            for value in ("0", "-.04", "- // sign\r\n 3", "2e400", "2e-400"):
                with self.subTest(quantity=quantity, value=value):
                    self.check(title + " " + value, INVALID, value)
        for value in ("3e-18", "1e-10", "1e-4", "1.1", "1e3", "1e6", "1e9", "1e12"):
            self.check("UNIT INDUCTANCE " + value, INVALID, value)
        self.check("UNIT INDUCTANCE megH UNIT INDUCTANCE +.001")

    def test_inductance_exact_powers(self):
        for exponent in range(0, 19, 3):
            for value in (f"1e-{exponent}", f"+ 010.0E-{exponent+1}"):
                self.check("UNIT INDUCTANCE " + value)
            for value in (f"1.000000000000000001e-{exponent}", f"0.999999999999999999e-{exponent}"):
                self.check("UNIT INDUCTANCE " + value, INVALID, value)

    def test_once_per_configuration(self):
        for quantity in ("CAPACITANCE", "RESISTANCE", "LENGTH"):
            with self.subTest(quantity=quantity):
                a, b = "UNIT " + quantity + " .75", "unit " + quantity.lower() + " 4"
                self.check(a + " " + a, DUPLICATE, a)
                branches = f"#IFDEF Choice\n{a}\n#ELSE\n{b}\n#ENDIF"
                self.check(branches)
                self.check(branches + "\n" + a, DUPLICATE, a)
                partial = f"#IFDEF Choice\n{a}\n#ENDIF\n{b}"
                self.check(partial, DUPLICATE, b, strict=False, severity="warning")
                self.check(partial, DUPLICATE, b)
        self.check("UNIT CAPACITANCE 5 UNIT LENGTH 5 UNIT RESISTANCE 5 UNIT INDUCTANCE kH")

    def test_boundaries(self):
        for suffix in ("", " mil", " +.5"):
            body = "UNIT LENGTH" + suffix
            for following in ("mil = COPY 2", 'm::"Pad B" = COPY 3', "cm { COPY 3 }", "UNIT::Aux = COPY 1",
                              "1 AND 2", "(1 AND 2) AND 3", "AND 1 2", "COPY 2", "UNIT RESISTANCE gOhm"):
                for gap in (" ", " // next\r\n "):
                    with self.subTest(body=body, following=following, gap=gap):
                        src = body + gap + following
                        tree, _ = self.trees(src)
                        self.assertEqual([n.source_text for n in tree.statements], [body, following])
                        self.check(src, None if suffix else MISSING, body)

    def test_reject_other_factors_and_variables(self):
        for quantity, bad in (("CAPACITANCE", "pH dF MFARAD"), ("LENGTH", "um nm ft inches"),
                              ("INDUCTANCE", "nF cH henry"), ("RESISTANCE", "M kR Mohms")):
            for symbol in bad.split():
                with self.subTest(quantity=quantity, symbol=symbol):
                    self.check("UNIT " + quantity + " " + symbol, SYNTAX, symbol)
            self.check("VARIABLE scaleKnob 5\nUNIT " + quantity + " scaleKnob", SYNTAX, "scaleKnob")

    def test_malformed_recovery(self):
        for suffix, site in (('"mil"', '"mil"'), ("cm::outer", "cm"), ("m::", "::"), ("5:local", "5"),
                             ("+mm", "+"), ("$amount", "$"), ("3 + 2", "+"), ("3 2", "2"), ("cm\ninch", "inch"),
                             ("[ Inner = 3 ]", "["), ("(Inner = 2)", "("), ("mm [ Nested = 2 ]", "[")):
            body = "UNIT LENGTH " + suffix
            for gap, tail in ((" ", "m::Keep = COPY 3"), ("\n", "CheckA { COPY 2 }"), (" ", "1 AND 2"),
                              ("\r\n", "UNIT INDUCTANCE gH")):
                with self.subTest(suffix=suffix, tail=tail):
                    src = body + gap + tail
                    start = body.rindex(site)
                    end = start + len(site)
                    self.check_diagnostics(src, [(SYNTAX, "error", start, end)])
                    tree, ds = parse_with_diagnostics(src)
                    self.assertEqual([(d.code, d.start_offset, d.end_offset) for d in ds],
                                     [("parser.parse_error", start, end)])
                    error, kept = tree.statements
                    self.assertIsInstance(error, ast.ErrorNode)
                    self.assertEqual((error.source_text, kept.source_text), (body, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        nodes = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual([(n["type"], offsets(n)) for n in nodes],
                                         [("ErrorNode", (0, len(body))),
                                          (type(kept).__name__, (len(body+gap), len(src)))])
