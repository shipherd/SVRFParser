"""Typed PERC PROPERTY fields and statement ownership."""

import json
import os

from svrf_parser import ast, parse_with_diagnostics
from tests.parser_checks import CrossParserChecks
from tests.reference_tree import offsets


HEAD = "PERC PROPERTY "
INVALID = "semantic.directive.invalid_value"


class PercPropertyBoundaries(CrossParserChecks):
    def test_numeric_range(self):
        prefix = HEAD + "UnitX [TOLERANCE Gain "
        for value in ("1e999", "1e-999", "1e250 * 1e250", "1e-250 * 1e-250", "EXP(1000)"):
            with self.subTest(value=value):
                self.check(prefix + value + "]", INVALID, value)
        self.check(prefix + "1e-250 Slope 1e250]")
        self.check(prefix + "SQRT(-1)]", "semantic.numeric.domain", "SQRT(-1)")

    def test_numeric_bindings_only_in_value_positions(self):
        prefix = HEAD + "RateX(RateX) RateX [TOLERANCE RateX "
        for declaration in ('VARIABLE RateX "text"', "VARIABLE RateX 1 2", "VARIABLE RateX 1e999",
                            "LAYER RateX 4", "RateX = COPY 3"):
            with self.subTest(declaration=declaration):
                self.check(declaration + "\n" + prefix + "1]")
                self.check(declaration + "\n" + prefix + "ABS(rateX) / 2]", INVALID, "rateX")
        self.check("VARIABLE RateX ENVIRONMENT\n" + prefix + "rateX]")
        self.check("VARIABLE RateX 2\n" + prefix + "rateX / 2]")
        self.check(prefix + "rateX]\nVARIABLE RateX 1 2", "semantic.variable.before_definition", "rateX")

    def test_conditional_scalar_bindings(self):
        body = HEAD + "UnitX [TOLERANCE Gain RateX]"
        before = "#IFDEF OptionX\nVARIABLE RateX 1 2\n#ELSE\n"
        after = "\n#ENDIF\n" + body
        self.check(before + "VARIABLE RateX 2" + after)
        self.check(before + 'VARIABLE RateX "text"' + after, INVALID, "RateX")

    def test_wrapped_qualified_names(self):
        src = ("VARIABLE String::RatioX 2\n" + HEAD + "String\n::UnitX Tolerance\n::Gain "
               "[TOLERANCE String\n::Gain String\n::RatioX]")
        tree, _ = self.trees(src)
        self.check(src)
        selector, prop, block = tree.statements[-1].arguments
        self.assertEqual(selector.component_type.name, "String::UnitX")
        self.assertEqual(prop.name, "Tolerance::Gain")
        name, value = block.items[0].arguments
        self.assertEqual((name.name, value.name), ("String::Gain", "STRING::RATIOX"))

    def test_wrapped_postfix_boundary(self):
        for body in (HEAD + "UnitX Gain", HEAD + "UnitX [TOLERANCE Gain 2]"):
            for tail in ("BaseX\nAREA > 1", "BaseX\nNOT LENGTH > 1", "(BaseX OR CapX)\nPERIMETER > 1"):
                with self.subTest(body=body, tail=tail):
                    tree, _ = self.trees(body + "\n" + tail)
                    left, right = tree.statements
                    self.assertEqual((left.source_text, right.source_text), (body, tail))
                    self.assertIsInstance(right, ast.DRCOp)

    def test_recover_tolerance_fields(self):
        for suffix, token in (("() Gain", ")"), ("[TOLERANCE Gain 2] extra", "extra"),
                              ("[TOLERANCE Gain ] stray", "]"),
                              ("[TOLERANCE Gain ] [TOLERANCE Rise 1]", "]"),
                              ("[TOLERANCE Gain 1", "[")):
            bad = HEAD + "UnitX " + suffix
            for tail in ("BaseX\nAREA > 1", "KeepX = COPY 4", HEAD + "OtherX Gain"):
                with self.subTest(suffix=suffix, tail=tail):
                    src = bad + "\n" + tail
                    pos = bad.index(token)
                    self.check_diagnostics(src, [("validation.parse_error", "error", pos, pos + len(token))])
                    tree, errors = parse_with_diagnostics(src)
                    self.assertEqual(len(errors), 1)
                    left, right = tree.statements
                    self.assertIsInstance(left, ast.ErrorNode)
                    self.assertEqual((left.source_text, right.source_text), (bad, tail))
                    if os.getenv("SVRF_NATIVE_EXE"):
                        a, b = json.loads(self.native(src, "--ast", "--spans"))["statements"]
                        self.assertEqual((a["type"], offsets(a)), ("ErrorNode", (0, len(bad))))
                        self.assertEqual((b["type"], offsets(b)), (type(right).__name__, (len(bad)+1, len(src))))
